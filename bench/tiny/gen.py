#!/usr/bin/env python3
"""Let the big local model write training data for the tiny one (distillation).

The generator sees the labels and their descriptions, never the test cases.
Tool arguments are sampled here, not by the model, and a message is kept only
if every value really appears in it, so labels cannot drift.
Runs on the live Ollama; sends no num_ctx so nothing reloads.
"""
import difflib, json, random, sys, urllib.request
from concurrent.futures import ThreadPoolExecutor

import tasks, tasks_hard

URL, MODEL = "http://127.0.0.1:11434/api/chat", "qwen4:35b-a3b-q4_K_M"
STYLES = ["short and casual, some with typos", "polite full sentences",
          "indirect: describe the problem without naming the tool, file type or topic keyword",
          "mixed languages: mostly English, about a third German or French",
          "terse notes from a busy engineer", "two or three sentences with a little irrelevant background, never more than 60 words"]
rng = random.Random(7)


def ask(prompt, n):
    schema = {"type": "object", "properties": {"messages": {"type": "array", "items": {"type": "string"}, "minItems": n, "maxItems": n}},
              "required": ["messages"]}
    body = {"model": MODEL, "stream": False, "think": False, "format": schema,
            "messages": [{"role": "user", "content": prompt}], "options": {"temperature": 0.9, "num_predict": 1500}}
    req = urllib.request.Request(URL, json.dumps(body).encode(), {"Content-Type": "application/json"})
    for _ in range(2):
        try:
            out = json.loads(urllib.request.urlopen(req, timeout=600).read())
            return [m.strip() for m in json.loads(out["message"]["content"])["messages"] if m.strip()]
        except Exception as e:
            print("retry", e, file=sys.stderr, flush=True)
    return []


def route_jobs():
    for slug, desc in tasks.RESIDENTS.items():
        what = desc if slug != "none" else "something none of these can do: " + "; ".join(v for k, v in tasks.RESIDENTS.items() if k != "none")
        rule = "a helper that does this" if slug != "none" else "help, but which is NOT"
        for style in STYLES:
            yield ("route", slug, f"Write 8 different messages a user might send when they need {rule}: {what}.\nStyle: {style}. "
                   "Vary the situation in every message. Do not mention any helper's name.", 8)


def kind_jobs():
    for kind, desc in tasks.KINDS.items():
        others = "; ".join(v for k, v in tasks.KINDS.items() if k != kind)
        for style in STYLES:
            yield ("kind", kind, f"Write 10 different requests whose job is: {desc}. They must clearly not be any of: {others}.\n"
                   f"The product is a studio with a CAD app, a chat companion and a story world. Style: {style}.", 10)


def sample_call():
    mat = rng.choice(["PLA", "PETG", "ABS", "ASA", "TPU"])
    r = rng.random()
    if r < 0.4:
        a = {"volumeCm3": rng.choice([rng.randint(2, 900), round(rng.uniform(1, 60), 1)]), "material": mat}
        if rng.random() < 0.35:
            a["infillPct"] = rng.choice([10, 15, 25, 30, 50, 60, 80, 100])
        if rng.random() < 0.2:
            a["nozzleMm"] = rng.choice([0.25, 0.6, 0.8])
        return "estimate_print_quote", a, "asking for price or print time"
    if r < 0.75:
        a = {"minWallMm": rng.choice([0.4, 0.6, 0.8, 1, 1.1, 1.2, 1.5, 2, 2.4, 3]), "maxOverhangDeg": rng.choice([20, 30, 35, 45, 50, 55, 60, 65, 75, 80])}
        if rng.random() < 0.3:
            a["maxBridgeMm"] = rng.choice([5, 8, 12, 18, 25, 40])
        if rng.random() < 0.3:
            a["process"] = rng.choice(["FDM", "SLA"])
        return "check_dfam_geometry", a, "asking whether the part will print"
    return "iso_fastener_fit", {"thread": rng.choice(["M2", "M2.5", "M3", "M4", "M5", "M6", "M8"])}, "asking for hole, counterbore or insert dimensions"


def grounded(msg, args):
    low = msg.lower().replace(",", ".")
    return all((f"{v:g}" if isinstance(v, (int, float)) else str(v).lower()) in low for v in args.values())


def tool_jobs():
    for i in range(70):
        calls = [sample_call() for _ in range(8)]
        lines = "\n".join(f"{n+1}. {why}; include exactly these values as digits: {json.dumps(a)}" for n, (_, a, why) in enumerate(calls))
        yield ("tool", calls, f"Write one user message for each item below, in order, about 3D printing. Style: {STYLES[i % len(STYLES)]}. "
               f"Keep material and thread names verbatim and do not use JSON.\n{lines}", 8)


def nocall_jobs():
    topics = ["general 3D printing questions that need no calculation", "thanks, greetings and small talk",
              "requests to send, delete, order or cancel something", "questions about the company, shipping or accounts",
              "requests to write marketing text or code", "complaints about a failed print with no numbers"]
    for topic in topics:
        for style in STYLES[:4]:
            yield ("nocall", None, f"Write 10 different user messages: {topic}. Style: {style}.", 10)


def norm(s):
    return " ".join(s.lower().split())


def main():
    held = [norm(q) for m in (tasks, tasks_hard) for block in (m.ROUTE, m.TOOL, m.KIND) for q, *_ in block]
    jobs = [*route_jobs(), *kind_jobs(), *tool_jobs(), *nocall_jobs()]
    seen, rows, dropped = set(), [], 0
    with ThreadPoolExecutor(2) as pool:
        for i, ((task, label, _, _), msgs) in enumerate(zip(jobs, pool.map(lambda j: ask(j[2], j[3]), jobs))):
            for n, msg in enumerate(msgs):
                key = norm(msg)
                if key in seen or any(difflib.SequenceMatcher(None, key, h).ratio() > 0.8 for h in held):
                    dropped += 1
                    continue
                if task == "tool":
                    if n >= len(label) or not grounded(msg, label[n][1]):
                        dropped += 1
                        continue
                    row = {"task": "tool", "q": msg, "tool": label[n][0], "args": label[n][1]}
                elif task == "nocall":
                    row = {"task": "tool", "q": msg, "tool": None, "args": {}}
                else:
                    row = {"task": task, "q": msg, "label": label}
                seen.add(key)
                rows.append(row)
            if i % 20 == 0:
                print(f"{i}/{len(jobs)} jobs, {len(rows)} kept, {dropped} dropped", flush=True)
    with open("train.jsonl", "w") as f:
        f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    print(f"DONE {len(rows)} kept, {dropped} dropped", {t: sum(r['task'] == t for r in rows) for t in ('route', 'tool', 'kind')})


if __name__ == "__main__":
    main()
