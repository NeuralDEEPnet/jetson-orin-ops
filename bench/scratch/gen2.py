#!/usr/bin/env python3
"""More route/kind training messages from a small local model, on a private Ollama.

The live Ollama is never called, so its prompt cache and memory are untouched.
The generator sees label descriptions, never the test cases; near-copies are dropped.
"""
import argparse, difflib, json, random, sys, time, urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

import tasks, tasks_hard

STYLES = ["short and casual, some with typos", "polite full sentences",
          "indirect: describe the problem without naming the tool, file type or topic keyword",
          "mixed: about a third German, French, Italian or Maltese, the rest English",
          "terse notes from a busy engineer", "two sentences with a little irrelevant background",
          "frustrated, something just went wrong", "a single fragment, no verb or punctuation"]
CONTEXTS = ["a two-person startup", "a school", "a 3D printing farm", "a restaurant", "a law office", "a game studio",
            "a charity", "a freelancer", "a hardware lab", "a marketing agency", "a clinic", "a logistics firm",
            "a student", "a retiree with a hobby", "an online shop", "an architect", "a robotics team", "a musician"]


def labels():
    for slug, desc in tasks.RESIDENTS.items():
        if slug == "none":
            desc = ("something none of these helpers can do (NOT: " +
                    "; ".join(v for k, v in tasks.RESIDENTS.items() if k != "none") + ")")
        yield "route", slug, desc
    for kind, desc in tasks.KINDS.items():
        others = "; ".join(v for k, v in tasks.KINDS.items() if k != kind)
        yield "kind", kind, f"{desc} (clearly not any of: {others}). The product is a CAD app, a chat companion and a story world"


def ask(url, model, desc, rng):
    prompt = (f"Write 10 different messages a user might send when they need: {desc}.\n"
              f"Writer: {rng.choice(CONTEXTS)} or {rng.choice(CONTEXTS)}. Style: {rng.choice(STYLES)}.\n"
              "Each message must differ in situation and wording. Never mention a helper or tool by name.")
    schema = {"type": "object", "properties": {"messages": {"type": "array", "items": {"type": "string"},
              "minItems": 10, "maxItems": 10}}, "required": ["messages"]}
    body = {"model": model, "stream": False, "think": False, "format": schema,
            "messages": [{"role": "user", "content": prompt}],
            "options": {"temperature": 1.0, "num_predict": 900, "seed": rng.randrange(1 << 30)}}
    req = urllib.request.Request(url + "/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
    out = json.loads(urllib.request.urlopen(req, timeout=600).read())
    return [m.strip() for m in json.loads(out["message"]["content"])["messages"] if m.strip()]


def norm(s):
    return " ".join(s.lower().split())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:11501")
    ap.add_argument("--model", default="qwen3.5:4b-q4_K_M")
    ap.add_argument("--per-label", type=int, default=1000)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--minutes", type=float, default=100)
    ap.add_argument("--out", default="gen2.jsonl")
    a = ap.parse_args()
    held = [norm(q) for m in (tasks, tasks_hard) for block in (m.ROUTE, m.TOOL, m.KIND) for q, *_ in block]
    rng, todo = random.Random(11), list(labels())
    seen, counts, dropped, t0 = set(), {(t, l): 0 for t, l, _ in todo}, 0, time.time()
    with open(a.out, "w") as f, ThreadPoolExecutor(a.workers) as pool:
        # Round robin over labels, so stopping early still leaves a balanced file.
        while time.time() - t0 < a.minutes * 60:
            open_labels = [x for x in todo if counts[x[:2]] < a.per_label]
            if not open_labels:
                break
            futs = {pool.submit(ask, a.url, a.model, d, random.Random(rng.random())): (t, l) for t, l, d in open_labels}
            for fut in as_completed(futs):
                task, label = futs[fut]
                try:
                    msgs = fut.result()
                except Exception as e:
                    print("fail", e, file=sys.stderr, flush=True)
                    continue
                for msg in msgs:
                    key = norm(msg)
                    if key in seen or any(difflib.SequenceMatcher(None, key, h).ratio() > 0.8 for h in held):
                        dropped += 1
                        continue
                    seen.add(key)
                    counts[task, label] += 1
                    f.write(json.dumps({"task": task, "q": msg, "label": label}, ensure_ascii=False) + "\n")
            f.flush()
            print(f"{time.time() - t0:.0f}s {len(seen)} kept, {dropped} dropped, min/label {min(counts.values())}", flush=True)
    print("DONE", len(seen), "kept", dropped, "dropped", flush=True)


if __name__ == "__main__":
    main()
