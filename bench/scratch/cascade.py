#!/usr/bin/env python3
"""Cascade: the n-gram model answers when it is sure, a small LLM takes the rest.

The confidence threshold is picked on the synthetic dev split, then applied once
to the hand-written cases. LLM answers are read from the earlier bench results.
"""
import json, os, random

import torch

import scratch as s

HOME = os.path.expanduser("~/ndn-bench/tiny")


def confident(model, task, texts):
    with torch.no_grad():
        p = s.logits_for(model(texts), [task] * len(texts)).softmax(1)
    conf, idx = p.max(1)
    return conf.tolist(), [s.LABELS[i][1] for i in idx.tolist()]


def main():
    s.DEV = "cpu"
    for t in s.MASK:
        s.MASK[t] = s.MASK[t].cpu()
    model = s.NGram()
    model.load_state_dict(torch.load("out/ngram.pt", map_location="cpu"))
    model.eval()

    # Same split as scratch.py.
    base = s.read_rows([f"{HOME}/train.jsonl"])
    every = s.read_rows([f"{HOME}/train.jsonl", "gen2.jsonl"])
    random.Random(1).shuffle(every)
    keys = {(r["task"], r["q"]) for r in base}
    dev = [r for r in every if (r["task"], r["q"]) not in keys][:1000]

    scored = []
    for task in s.HEADS:
        rows = [r for r in dev if r["task"] == task]
        conf, got = confident(model, task, [r["q"] for r in rows])
        scored += [(c, g == r["label"]) for c, g, r in zip(conf, got, rows)]
    scored.sort(reverse=True)

    llm = {}
    for f in ("results_tasks.json", "results_tasks_hard.json"):
        for m, res in json.load(open(f"{HOME}/{f}")).items():
            for r in res["rows"]:
                llm.setdefault(m, {})[r["task"], r["q"]] = r["ok"]

    out = []
    for target in (0.90, 0.95, 0.98):
        hits, threshold = 0, 1.01
        for n, (c, ok) in enumerate(scored, 1):
            hits += ok
            if n >= 50 and hits / n >= target:
                threshold = c
        local = right = total = 0
        rest = []
        for task, cases in s.TEST.items():
            conf, got = confident(model, task, [q for q, _ in cases])
            for (q, want), c, g in zip(cases, conf, got):
                total += 1
                if c >= threshold:
                    local += 1
                    right += g == want
                else:
                    rest.append((task, q))
        row = {"dev_precision_target": target, "threshold": threshold, "answered_by_ngram": local,
               "ngram_right": right, "of": total}
        for m in ("gemma4:e2b-it-qat", "qwen3.5:4b-q4_K_M", "shelter-qwen08-lora"):
            if m in llm:
                row[f"total_with_{m}"] = right + sum(llm[m][k] for k in rest)
        out.append(row)
        print(row)
    json.dump(out, open("cascade.json", "w"), indent=1)


if __name__ == "__main__":
    main()
