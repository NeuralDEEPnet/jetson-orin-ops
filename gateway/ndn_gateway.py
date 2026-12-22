#!/usr/bin/env python3
"""NDN gateway: one authenticated OpenAI-compatible front door for the Orin (stdlib only).
Designed by Neural Deep Net.

  - Bearer API keys, one per product (3dj, sketchmonkey, aibeing...), from a JSON file, each with a rate limit.
  - Routes by model name to a local upstream (Ollama, llama-server, ninfer...). Unknown model -> 404.
  - At most N requests per upstream at once (default 1); the rest wait, then get 503 + Retry-After.
  - Answers 503 + Retry-After while a design job holds ~/ndn-studio/.heavy.lock (the lock studio.py and the other
    design jobs take; read from /proc/locks, so the gateway never takes it) or the marker ~/.config/ndn/heavy_job
    exists. Set "pause_on_heavy": false to turn the lock check off. Keeps LLM calls and GPU jobs apart.
  - Key header: `Authorization: Bearer <key>` (any case), a bare key in `Authorization`, `x-api-key` or `api-key`. Failed auth is logged with
    the header style and key length only, never the key.
  - /healthz (no auth): power, temperatures, memory, queue depth, cloud budget. /v1/models (auth).

Cloud spillover with a hard monthly spend cap (see gateway/README.md):
  - OFF unless "cloud_enabled": true AND a "cloud" block with "monthly_cap_usd" is configured. Fail closed: if the
    spend ledger cannot be read or written, spillover is disabled.
  - Used only when the Orin cannot serve a /v1/chat/completions request (heavy job, queue full, upstream down), only
    for models listed in cloud.models (so private models such as medgemma never leave the box), and only for keys
    without "allow_cloud": false.
  - Every call reserves its worst-case cost BEFORE it is sent; if spent + reserved + worst case would pass the cap the
    request is refused (503), never sent. Actual cost (from the reply's usage, x safety_factor) is booked afterwards.
  - Alert at cloud.alert_pct (default 80) of the cap: a line in the journal, an ALERT file, an optional webhook, and
    "cloud.alert" in /healthz. Fires once per month.

Config (JSON), default ~/.config/ndn/gateway.json: see gateway/gateway.example.json
"""
import glob, hashlib, hmac, json, os, threading, time, urllib.request, urllib.error
from collections import defaultdict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CONF = os.environ.get("NDN_GATEWAY_CONF", os.path.expanduser("~/.config/ndn/gateway.json"))
HEAVY_FILE = os.path.expanduser("~/.config/ndn/heavy_job")  # optional manual marker
STUDIO_LOCK = os.path.expanduser("~/ndn-studio/.heavy.lock")  # flock held by studio.py and the other design jobs
cfg = {}
sems, waiting, hits = {}, defaultdict(int), defaultdict(deque)
lock = threading.Lock()
budget = None  # CloudBudget, or None while spillover is off

CLOUD_PATH = "/v1/chat/completions"


class CloudBudget:
    """Monthly (UTC) cloud spend ledger with reserve-before-send accounting. Thread safe, append-only JSON lines."""

    def __init__(self, ledger, cap_usd, alert_pct=80, alert_file=None, webhook=None, now=time.time):
        self.ledger, self.cap, self.alert_pct = ledger, float(cap_usd), float(alert_pct)
        self.alert_file, self.webhook, self.now = alert_file, webhook, now
        self.lk = threading.Lock()
        self.month, self.spent, self.reserved, self.alerted = None, 0.0, 0.0, set()
        self.ok = True
        os.makedirs(os.path.dirname(ledger), exist_ok=True)
        with self.lk:
            self._roll()

    def _month(self):
        return time.strftime("%Y-%m", time.gmtime(self.now()))

    def _roll(self):
        """Load the ledger for the current month. Any unreadable line disables spillover (fail closed)."""
        m = self._month()
        if m == self.month:
            return
        self.month, self.spent, self.alerted = m, 0.0, set()
        try:
            if os.path.exists(self.ledger):
                for line in open(self.ledger):
                    if not line.strip():
                        continue
                    e = json.loads(line)
                    if e.get("month") != m:
                        continue
                    if e.get("event"):
                        self.alerted.add(e["event"])
                    else:
                        self.spent += float(e["usd"])
            self.ok = True
        except (OSError, ValueError, KeyError, TypeError) as ex:
            self.ok = False
            print(f"cloud budget: ledger unreadable, spillover disabled: {ex}", flush=True)

    def _append(self, entry):
        entry["ts"], entry["month"] = int(self.now()), self.month
        try:
            with open(self.ledger, "a") as f:
                f.write(json.dumps(entry) + "\n")
                f.flush()
                os.fsync(f.fileno())
            return True
        except OSError as ex:
            self.ok = False
            print(f"cloud budget: ledger write failed, spillover disabled: {ex}", flush=True)
            return False

    def reserve(self, worst_usd):
        """True if a call costing at most worst_usd fits under the cap; the amount is then held until settle()."""
        with self.lk:
            self._roll()
            if not self.ok or self.spent + self.reserved + worst_usd > self.cap:
                return False
            self.reserved += worst_usd
            return True

    def settle(self, worst_usd, actual_usd, meta=None):
        """Release the hold and book what was really spent (worst case if unknown or higher than reserved)."""
        with self.lk:
            self.reserved = max(0.0, self.reserved - worst_usd)
            actual = worst_usd if actual_usd is None else actual_usd
            self.spent += actual
            self._append(dict(meta or {}, usd=round(actual, 8)))
            self._alerts()

    def _alerts(self):
        pct = 100 * self.spent / self.cap if self.cap else 100
        for name, level in (("alert", self.alert_pct), ("capped", 100.0)):
            if pct >= level and name not in self.alerted:
                self.alerted.add(name)
                self._append({"event": name, "spent_usd": round(self.spent, 4)})
                msg = (f"NDN gateway cloud spend {pct:.0f}% of cap: ${self.spent:.2f} of ${self.cap:.2f} "
                       f"for {self.month}" + (" - CAP REACHED, cloud spillover now refused" if name == "capped" else ""))
                print("ALERT " + msg, flush=True)
                if self.alert_file:
                    try:
                        with open(self.alert_file, "a") as f:
                            f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(self.now()))} {msg}\n")
                    except OSError:
                        pass
                if self.webhook:
                    threading.Thread(target=self._post, args=(msg,), daemon=True).start()

    def _post(self, msg):
        try:
            req = urllib.request.Request(self.webhook, json.dumps({"text": msg}).encode(), {"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=10).read()
        except Exception as ex:
            print(f"alert webhook failed: {str(ex)[:100]}", flush=True)

    def status(self):
        with self.lk:
            self._roll()
            return {"month": self.month, "spent_usd": round(self.spent, 4), "reserved_usd": round(self.reserved, 4),
                    "cap_usd": self.cap, "pct": round(100 * self.spent / self.cap, 1), "ok": self.ok,
                    "alert": "capped" if "capped" in self.alerted else "alert" if "alert" in self.alerted else None}


def read_env_key(path, name):
    for line in open(os.path.expanduser(path)):
        line = line.strip()
        if line.startswith(name + "="):
            return line.split("=", 1)[1].strip().strip("\"'")
    raise KeyError(name)


def setup_cloud():
    """Build the budget from config, or leave spillover off. Never prints the cloud key."""
    global budget
    budget = None
    c = cfg.get("cloud") or {}
    if not cfg.get("cloud_enabled"):
        return
    try:
        cap = float(c["monthly_cap_usd"])
        assert cap > 0 and c["models"] and c["prices_usd_per_mtok"]
        c["_key"] = read_env_key(c["key_file"], c.get("key_name", "GEMINI_API_KEY"))
    except (KeyError, ValueError, AssertionError, OSError):
        print("cloud_enabled is set but the cloud block is incomplete (needs monthly_cap_usd, models, "
              "prices_usd_per_mtok, key_file): spillover stays OFF", flush=True)
        return
    state = os.path.expanduser(c.get("state_dir", "~/.local/state/ndn-gateway"))
    budget = CloudBudget(os.path.join(state, "spend.jsonl"), cap, c.get("alert_pct", 80),
                         os.path.join(state, "ALERT"), c.get("alert_webhook_url"))
    print(f"cloud spillover ON: cap ${cap:.2f}/month, alert at {budget.alert_pct:.0f}%", flush=True)


def load():
    global cfg
    cfg = json.load(open(CONF))
    for url in set(cfg["routes"].values()):
        sems.setdefault(url, threading.BoundedSemaphore(cfg.get("max_concurrent", {}).get(url, 1)))
    setup_cloud()


def token_from(headers):
    """Key from `Authorization: Bearer`, `x-api-key` or `api-key`. Returns (token, header_style)."""
    a = headers.get("Authorization", "").strip()
    if a[:7].lower() == "bearer ":
        return a[7:].strip(), "bearer"
    if a and " " not in a:  # raw key in Authorization, no scheme
        return a, "authorization-raw"
    for h in ("x-api-key", "api-key"):
        if headers.get(h):
            return headers[h].strip(), h
    return "", ("authorization-other" if a else "none")


def auth(headers, peer=""):
    tok, style = token_from(headers)
    who = check(tok)
    if not who:  # never log the token itself, only its shape
        print(f"auth FAIL peer={peer} header={style} len={len(tok)} prefix_ok={tok.startswith('sk-ndn-')}", flush=True)
    return who


def check(tok):
    for k, v in cfg["keys"].items():  # constant-time compare against every key
        if hmac.compare_digest(hashlib.sha256(k.encode()).digest(), hashlib.sha256(tok.encode()).digest()):
            return v
    return None


def heavy_running():
    """True while a design job holds ~/ndn-studio/.heavy.lock (read from /proc/locks, takes no lock)
    or the marker file exists."""
    if os.path.exists(HEAVY_FILE):
        return True
    if not cfg.get("pause_on_heavy", True):
        return False
    try:
        ino = os.stat(STUDIO_LOCK).st_ino
        return any(f":{ino} " in l and "FLOCK" in l for l in open("/proc/locks"))
    except OSError:
        return False


def rate_ok(name, rpm):
    now = time.time()
    with lock:
        q = hits[name]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= rpm:
            return False
        q.append(now)
        return True


def health():
    h = {"ts": int(time.time()), "queue": dict(waiting), "heavy_job": heavy_running()}
    if budget:
        h["cloud"] = budget.status()
    temps = {}
    for z in glob.glob("/sys/class/thermal/thermal_zone*"):
        try:
            temps[open(z + "/type").read().strip()] = int(open(z + "/temp").read()) / 1000
        except (OSError, ValueError):
            pass
    h["temps_c"] = temps
    try:
        mem = dict(l.split(":") for l in open("/proc/meminfo").read().splitlines())
        h["mem_available_gb"] = round(int(mem["MemAvailable"].split()[0]) / 1048576, 1)
        h["swap_free_gb"] = round(int(mem["SwapFree"].split()[0]) / 1048576, 1)
    except (OSError, KeyError, ValueError):
        pass
    return h


def cost_usd(cmodel, prompt_tokens, out_tokens):
    p = cfg["cloud"]["prices_usd_per_mtok"][cmodel]
    return (prompt_tokens * p["in"] + out_tokens * p["out"]) / 1e6 * cfg["cloud"].get("safety_factor", 1.25)


def cloud_call(who, model, body, path, reason):
    """Try to serve one request from the cloud under the cap. Returns (status, obj) or None if not allowed/possible."""
    c = cfg.get("cloud") or {}
    cmodel = (c.get("models") or {}).get(model)
    if not budget or not cmodel or path != CLOUD_PATH or who.get("allow_cloud", True) is False:
        return None
    try:
        req = json.loads(body)
        out_cap = min(int(req.get("max_tokens") or c.get("default_max_tokens", 2048)), int(c.get("max_output_tokens", 4096)))
        req.update(model=cmodel, max_tokens=out_cap, stream=False)
        req.pop("stream_options", None)
        if c.get("reasoning_effort"):
            req["reasoning_effort"] = c["reasoning_effort"]
        payload = json.dumps(req).encode()
        worst = cost_usd(cmodel, len(payload) // 2 + 1, out_cap + int(c.get("thinking_allowance_tokens", 0)))
    except (ValueError, KeyError, TypeError):
        return None
    if not budget.reserve(worst):
        print(f"cloud refused (cap/reserve) for {who['name']} {model}: reason={reason}", flush=True)
        return None
    actual, result = None, None
    try:
        r = urllib.request.Request(c["base_url"].rstrip("/") + "/chat/completions", payload,
                                   {"Content-Type": "application/json", "Authorization": "Bearer " + c["_key"]})
        with urllib.request.urlopen(r, timeout=c.get("timeout_s", 120)) as resp:
            obj = json.loads(resp.read())
        u = obj.get("usage") or {}
        if "prompt_tokens" in u and "total_tokens" in u:  # total - prompt also covers hidden thinking tokens
            actual = cost_usd(cmodel, u["prompt_tokens"], u["total_tokens"] - u["prompt_tokens"])
        else:
            actual = worst  # no usage reported: book the worst case
        obj["model"] = model
        result = (200, obj)
    except urllib.error.HTTPError as e:
        actual = 0.0 if e.code in (400, 401, 403, 404, 429) else worst  # rejected requests are not billed
        result = None
        print(f"cloud upstream HTTP {e.code}", flush=True)
    except Exception as e:  # unknown outcome (timeout etc.): assume the worst was billed
        actual, result = worst, None
        print(f"cloud call failed: {str(e)[:100]}", flush=True)
    finally:
        budget.settle(worst, actual if actual is not None else worst,
                      {"key": who["name"], "model": model, "cloud_model": cmodel, "reason": reason})
    if result:
        print(f'{time.strftime("%H:%M:%S")} {who["name"]} {model} {path} -> CLOUD ({reason}) ${actual:.5f}', flush=True)
    return result


class H(BaseHTTPRequestHandler):
    def reply(self, code, obj, extra=None):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path == "/healthz":
            return self.reply(200, health())
        who = auth(self.headers, self.client_address[0])
        if not who:
            return self.reply(401, {"error": "bad key"})
        if self.path == "/v1/models":
            return self.reply(200, {"object": "list", "data": [{"id": m, "object": "model"} for m in cfg["routes"]]})
        self.reply(404, {"error": "not found"})

    def spill(self, who, model, body, reason, fail_code, fail_obj, fail_hdr):
        """Cloud fallback if allowed under the cap, else the original local failure reply."""
        res = cloud_call(who, model, body, self.path, reason)
        if res:
            return self.reply(res[0], res[1], {"X-NDN-Served-By": "cloud"})
        self.reply(fail_code, fail_obj, fail_hdr)

    def do_POST(self):
        who = auth(self.headers, self.client_address[0])
        if not who:
            return self.reply(401, {"error": "bad key"})
        if not rate_ok(who["name"], who.get("rpm", 30)):
            return self.reply(429, {"error": "rate limit"}, {"Retry-After": "10"})
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        try:
            model = json.loads(body)["model"]
            up = cfg["routes"][model]
        except (ValueError, KeyError):
            return self.reply(404, {"error": "unknown model", "models": list(cfg["routes"])})
        if heavy_running():
            return self.spill(who, model, body, "heavy", 503, {"error": "heavy job running"}, {"Retry-After": "60"})
        with lock:
            waiting[up] += 1
        got = sems[up].acquire(timeout=cfg.get("queue_wait_s", 30))
        with lock:
            waiting[up] -= 1
        if not got:
            return self.spill(who, model, body, "busy", 503, {"error": "busy"}, {"Retry-After": "15"})
        down = None
        try:
            req = urllib.request.Request(up + self.path, body, {"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=cfg.get("upstream_timeout_s", 600)) as r:
                self.reply(r.status, json.loads(r.read()))
        except urllib.error.HTTPError as e:
            self.reply(e.code, {"error": "upstream", "detail": e.read().decode()[:300]})
        except Exception as e:
            down = str(e)[:200]
        finally:
            sems[up].release()
            print(f'{time.strftime("%H:%M:%S")} {who["name"]} {model} {self.path}', flush=True)
        if down is not None:  # slot already released, so the Orin serves again the moment it is back
            self.spill(who, model, body, "down", 502, {"error": "upstream down", "detail": down}, None)

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    load()
    host, port = cfg.get("listen", "127.0.0.1:8800").rsplit(":", 1)
    print("NDN gateway on", host, port, flush=True)
    ThreadingHTTPServer((host, int(port)), H).serve_forever()
