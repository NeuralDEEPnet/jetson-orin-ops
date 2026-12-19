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
  - /healthz (no auth): power, temperatures, memory, queue depth. /v1/models (auth).
  - Cloud spillover is OFF. A route may name "cloud_url", but it is used only if the config sets
    "cloud_enabled": true AND "daily_cloud_cap_usd" is set; neither is set by default.

Config (JSON), default ~/.config/ndn/gateway.json:
  {"listen": "127.0.0.1:8800",
   "keys": {"sk-ndn-...": {"name": "aibeing", "rpm": 60}},
   "routes": {"qwen4": "http://127.0.0.1:11434", "qwen3.6-35b-a3b": "http://127.0.0.1:8089"},
   "max_concurrent": {"http://127.0.0.1:11434": 1}, "queue_wait_s": 30}
"""
import glob, hashlib, hmac, json, os, sys, threading, time, urllib.request, urllib.error
from collections import defaultdict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CONF = os.environ.get("NDN_GATEWAY_CONF", os.path.expanduser("~/.config/ndn/gateway.json"))
HEAVY_FILE = os.path.expanduser("~/.config/ndn/heavy_job")  # optional manual marker
STUDIO_LOCK = os.path.expanduser("~/ndn-studio/.heavy.lock")  # flock held by studio.py and the other design jobs
cfg = {}
sems, waiting, hits = {}, defaultdict(int), defaultdict(deque)
lock = threading.Lock()


def load():
    global cfg
    cfg = json.load(open(CONF))
    for url in set(cfg["routes"].values()):
        sems.setdefault(url, threading.BoundedSemaphore(cfg.get("max_concurrent", {}).get(url, 1)))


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
            return self.reply(503, {"error": "heavy job running"}, {"Retry-After": "60"})
        with lock:
            waiting[up] += 1
        got = sems[up].acquire(timeout=cfg.get("queue_wait_s", 30))
        with lock:
            waiting[up] -= 1
        if not got:
            return self.reply(503, {"error": "busy"}, {"Retry-After": "15"})
        try:
            req = urllib.request.Request(up + self.path, body, {"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=cfg.get("upstream_timeout_s", 600)) as r:
                self.reply(r.status, json.loads(r.read()))
        except urllib.error.HTTPError as e:
            self.reply(e.code, {"error": "upstream", "detail": e.read().decode()[:300]})
        except Exception as e:
            self.reply(502, {"error": "upstream down", "detail": str(e)[:200]})
        finally:
            sems[up].release()
            print(f'{time.strftime("%H:%M:%S")} {who["name"]} {model} {self.path}', flush=True)

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    load()
    host, port = cfg.get("listen", "127.0.0.1:8800").rsplit(":", 1)
    print("NDN gateway on", host, port, flush=True)
    ThreadingHTTPServer((host, int(port)), H).serve_forever()
