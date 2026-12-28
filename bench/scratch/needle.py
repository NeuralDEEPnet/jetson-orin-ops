#!/usr/bin/env python3
"""Needle 3 (Cactus Compute, open weights) on the Shelter tool job, stock and LoRA-tuned.

  needle.py data                      write needle_train.jsonl from train.jsonl
  cactus finetune needle_train.jsonl --checkpoint needle3.safetensors --out lora.safetensors
  needle.py eval [--lora lora.safetensors]
Run with CACTUS_TELEMETRY=0. Scored with the same 4-bit numerics the export ships.
"""
import argparse, json, os, statistics, time

import tasks, tasks_hard

SPECS = [t["function"] for t in tasks.TOOLS]


def key(name):
    return name.replace("_", "").lower()


def data(src):
    n = 0
    with open("needle_train.jsonl", "w") as f:
        for line in open(src):
            r = json.loads(line)
            if r["task"] != "tool":
                continue
            answers = [{"name": r["tool"], "arguments": r["args"]}] if r["tool"] else []
            f.write(json.dumps({"query": r["q"], "tools": SPECS, "answers": answers}, ensure_ascii=False) + "\n")
            n += 1
    print(n, "rows")


def same(got, want):
    if isinstance(want, (int, float)):
        try:
            return abs(float(got) - want) < 1e-6
        except (TypeError, ValueError):
            return False
    return "".join(str(got).split()).lower() == "".join(want.split()).lower()


def evaluate(a):
    import jax.numpy as jnp
    from cactus.model.architecture import SimpleAttentionNetwork
    from cactus.model.checkpoints import read_adapter
    from cactus.model.finetune import THINK_START, TOOL_CALL_START, TOOL_CALL_END, merge_lora, render_example
    from cactus.model.quantize import WEIGHT_BITS, configure_deploy, cq_ste_params
    from cactus.model.run import generate, load_checkpoint
    from cactus.model.tokenizer import get_tokenizer

    params, config = load_checkpoint(a.checkpoint)
    config.dtype = "float32"
    params = {k: v for k, v in params.items()}
    import jax
    params = jax.tree.map(lambda x: jnp.asarray(x, jnp.float32), params)
    total = sum(x.size for x in jax.tree.leaves(params))
    if a.lora:
        ad = read_adapter(a.lora)
        lora = {tuple(k.split("/")): {m: jnp.asarray(v[m]) for m in ("A", "B")} for k, v in ad["lora"].items()}
        params = merge_lora(params, lora, ad["scale"])
    configure_deploy(act_bits=getattr(config, "act_bits", 8), kv_bits=getattr(config, "kv_bits", 8))
    params = cq_ste_params(params, WEIGHT_BITS)
    model, tok = SimpleAttentionNetwork(config), get_tokenizer(config.vocab_size)

    res = {"model": "needle3" + ("+lora" if a.lora else ""), "params": int(total)}
    times = []
    for label, cases in (("easy", tasks.TOOL), ("hard", tasks_hard.TOOL)):
        ok = names = 0
        wrong = []
        for q, tool, args in cases:
            (head, turn), _, _ = render_example({"query": q, "tools": SPECS, "answers": []})
            t0 = time.time()
            text = generate(model, params, tok, (head, turn + THINK_START + "\n"), max_new_tokens=160, stream=False)
            times.append(time.time() - t0)
            calls = []
            if TOOL_CALL_START in text:
                try:
                    calls = json.loads(text.split(TOOL_CALL_START, 1)[1].split(TOOL_CALL_END)[0])
                except ValueError:
                    calls = [{"name": "unparsable"}]
            first = calls[0] if calls and isinstance(calls[0], dict) else {}
            got, given = first.get("name"), first.get("arguments") or {}
            # Needle writes parameter names in snake_case (min_wall_mm for minWallMm).
            given = {key(k): v for k, v in given.items()}
            names += got == tool
            good = got == tool and all(same(given.get(key(k)), v) for k, v in args.items())
            ok += good
            if not good:
                wrong.append([q, tool, got, given])
        res[label] = {"exact": ok, "name": names, "of": len(cases), "wrong": wrong}
    res["median_s"] = statistics.median(times)
    json.dump(res, open(f"needle_{'lora' if a.lora else 'stock'}.json", "w"), indent=1, ensure_ascii=False)
    print(res["model"], f"params {total:,}", " ".join(f"{k} exact {res[k]['exact']}/{res[k]['of']} name {res[k]['name']}" for k in ("easy", "hard")),
          f"median {res['median_s']:.2f}s")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["data", "eval"])
    ap.add_argument("--train", default=os.path.expanduser("~/ndn-bench/tiny/train.jsonl"))
    ap.add_argument("--checkpoint", default="needle3.safetensors")
    ap.add_argument("--lora")
    a = ap.parse_args()
    data(a.train) if a.what == "data" else evaluate(a)


if __name__ == "__main__":
    main()
