#!/usr/bin/env python3
"""Run the tiny-model Shelter tests against an Ollama server.

  python3 bench.py --url http://127.0.0.1:11500 --models a b c --out results.json

Never send num_ctx: on the live server a different value reloads the model.
"""
import argparse, glob, importlib, json, re, statistics, threading, time, urllib.request

from tasks import KIND, KINDS, RESIDENTS, ROUTE, TOOL, TOOLS


def post(url, path, body, timeout=600):
    req = urllib.request.Request(url + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=timeout).read())


def rails_w():
    """Total board power from the INA3221 rails, or None off-Jetson."""
    total, seen = 0.0, False
    for mon in glob.glob("/sys/class/hwmon/hwmon*"):
        for i in (1, 2, 3):
            try:
                mv = float(open(f"{mon}/in{i}_input").read())
                ma = float(open(f"{mon}/curr{i}_input").read())
            except (OSError, ValueError):
                continue
            total, seen = total + mv * ma / 1e6, True
    return total if seen else None


class Power(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.samples, self.stop = [], threading.Event()

    def run(self):
        while not self.stop.wait(0.25):
            w = rails_w()
            if w is not None:
                self.samples.append(w)


def chat(url, model, system, user, extra, think):
    body = {"model": model, "stream": False, **({} if ":11434" in url else {"keep_alive": "5m"}),
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "options": {"temperature": 0, "num_predict": 300}, **extra}
    if think:
        body["think"] = False
    t = time.time()
    out = post(url, "/api/chat", body)
    return out, time.time() - t


def choice_schema(key, values):
    return {"format": {"type": "object", "properties": {key: {"type": "string", "enum": list(values)}}, "required": [key]}}


def pick(out, key):
    try:
        return json.loads(out["message"]["content"]).get(key)
    except (ValueError, AttributeError, KeyError):
        return None


def same(got, want):
    if isinstance(want, (int, float)):
        try:
            return abs(float(got) - want) < 1e-6
        except (TypeError, ValueError):
            return False
    return "".join(str(got).split()).lower() == "".join(want.split()).lower()


def regex_kind(text):
    """Port of agent-shelter packages/model-router/src/classify.ts (no image)."""
    rules = [
        ("plan-3d", r"complex 3d|3d upgrade|3d engine|cad architecture|brep engine|geometric kernel|cad planning|parametric engine upgrade"),
        ("plan-max", r"from scratch|from zero|greenfield|whole platform|really complex|master prompt|big app|app planning|plan-max"),
        ("plan", r"new plan|planning|think through|think hard|architecture|strategy|spec out|design the system|plan the"),
        ("repair", r"repair|unparsable|does not close|non-?manifold|quality pass|parity (delta|failed)|refine the script"),
    ]
    cad = r"\b(cad|stl|step|brep|fillet|chamfer|parametric|replicad|opencascade|wall thickness|heat-?set|t-slot|m[2-8]\b|print-ready|dfam)\b"
    vision = r"\b(photo|photograph|image to|img2|from (a |the )?photo|caliper|broken part)\b"
    later = [
        ("eval", r"eval|judge|probe bank|mind (train|distill)|shelter resident"),
        ("story", r"dreamscape|waymark|mutateworld|portal|genie|dusk|amber world"),
        ("classify", r"triage|classify|json_object|sentiment|mood board|compose brief"),
        ("hard", r"multi-file|refactor the app|schema migration|cross-app"),
    ]
    def hit(p):
        return re.search(rf"\b({p})\b", text, re.I)
    for k, p in rules:
        if hit(p):
            return "plan" if k.startswith("plan") else k
    if re.search(vision, text, re.I) and re.search(cad, text, re.I):
        return "cad-vision"
    if re.search(cad, text, re.I):
        return "cad"
    for k, p in later:
        if hit(p):
            return k
    return "chat"


def system_prompts():
    """Shared by the test and by training, so the two cannot drift."""
    cat = "\n".join(f"- {k}: {v}" for k, v in RESIDENTS.items())
    kinds = "\n".join(f"- {k}: {v}" for k, v in KINDS.items())
    return {
        "route": "You route a visitor of AI Agent Shelter to one resident. Residents:\n" + cat + '\nAnswer as JSON {"resident": "<slug>"}.',
        "tool": "You are a helper with tools. Call a tool only when one clearly fits the request; otherwise reply in one short sentence.",
        "kind": "Classify the request into one job kind:\n" + kinds + '\nAnswer as JSON {"kind": "<kind>"}.',
    }


def run_model(url, model):
    info = post(url, "/api/show", {"model": model})
    think = "thinking" in info.get("capabilities", [])
    system = system_prompts()
    jobs = []
    for q, want in ROUTE:
        jobs.append(("route", q, want, system["route"], choice_schema("resident", RESIDENTS)))
    for q, tool, args in TOOL:
        jobs.append(("tool", q, (tool, args), system["tool"], {"tools": TOOLS}))
    for q, want in KIND:
        jobs.append(("kind", q, want, system["kind"], choice_schema("kind", KINDS)))

    t0 = time.time()
    chat(url, model, "Reply OK.", "OK?", {}, think)
    load_s = time.time() - t0
    size = next((m for m in post_get(url, "/api/ps")["models"] if m["name"] == model), {})

    power, rows = Power(), []
    power.start()
    busy, tokens, gen_ns = 0.0, 0, 0
    for task, q, want, system, extra in jobs:
        try:
            out, secs = chat(url, model, system, q, extra, think)
        except Exception as e:
            rows.append({"task": task, "q": q, "ok": False, "got": f"error: {e}", "s": None})
            continue
        busy += secs
        tokens += out.get("eval_count", 0)
        gen_ns += out.get("eval_duration", 0)
        if task == "tool":
            calls = out["message"].get("tool_calls") or []
            got = (calls[0]["function"]["name"], calls[0]["function"].get("arguments") or {}) if calls else (None, {})
            tool, args = want
            name_ok = got[0] == tool
            ok = name_ok and all(same(got[1].get(k), v) for k, v in args.items())
            rows.append({"task": task, "q": q, "ok": ok, "name_ok": name_ok, "got": got, "s": secs})
        else:
            got = pick(out, "resident" if task == "route" else "kind")
            rows.append({"task": task, "q": q, "ok": got == want, "got": got, "want": want, "s": secs})
    power.stop.set()
    power.join()

    lat = sorted(r["s"] for r in rows if r["s"] is not None)
    watts = statistics.mean(power.samples) if power.samples else None
    summary = {"model": model, "load_s": round(load_s, 1), "mem_gb": round(size.get("size", 0) / 1e9, 1),
               "gpu_pct": round(100 * size.get("size_vram", 0) / size["size"]) if size.get("size") else None,
               "p50_s": round(statistics.median(lat), 2) if lat else None,
               "p90_s": round(lat[int(len(lat) * 0.9)], 2) if lat else None,
               "tok_s": round(tokens / (gen_ns / 1e9), 1) if gen_ns else None,
               "watts": round(watts, 1) if watts else None,
               "joules_per_req": round(watts * busy / len(lat), 1) if watts and lat else None,
               "errors": sum(r["s"] is None for r in rows)}
    for t in ("route", "tool", "kind"):
        sub = [r for r in rows if r["task"] == t]
        summary[t] = f"{sum(r['ok'] for r in sub)}/{len(sub)}"
    summary["tool_name"] = f"{sum(r.get('name_ok', False) for r in rows)}/{len(TOOL)}"
    return summary, rows


def post_get(url, path):
    return json.loads(urllib.request.urlopen(url + path, timeout=30).read())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:11500")
    ap.add_argument("--models", nargs="+", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--cases", default="tasks", help="module with ROUTE, TOOL, KIND (tasks or tasks_hard)")
    a = ap.parse_args()
    global ROUTE, TOOL, KIND
    cases = importlib.import_module(a.cases)
    ROUTE, TOOL, KIND = cases.ROUTE, cases.TOOL, cases.KIND
    print(f"regex baseline kind: {sum(regex_kind(q) == w for q, w in KIND)}/{len(KIND)}", flush=True)
    try:
        results = json.load(open(a.out))
    except (OSError, ValueError):
        results = {}
    for model in a.models:
        try:
            summary, rows = run_model(a.url, model)
        except Exception as e:
            print(json.dumps({"model": model, "failed": str(e)}), flush=True)
            continue
        results[model] = {"summary": summary, "rows": rows}
        json.dump(results, open(a.out, "w"), indent=1, ensure_ascii=False)
        print(json.dumps(summary), flush=True)
        try:
            post(a.url, "/api/generate", {"model": model, "keep_alive": 0}) if "11434" not in a.url else None
        except Exception:
            pass


if __name__ == "__main__":
    main()
