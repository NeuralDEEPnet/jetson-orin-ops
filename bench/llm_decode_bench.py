#!/usr/bin/env python3
"""Generation-throughput benchmark for any local LLM server (stdlib only).

Reports two rates per prompt: `tok_s` is end-to-end (request start to last token, so it
includes prefill) and, for the openai backend, which streams, `decode_tok_s` is measured
from the first token to the last. SGLang's /generate is not streamed here, so it reports
end-to-end only.

Use it to A/B a baseline server against a speculative one (e.g. SoloSpec on
SGLang/vLLM) on the same prompts, and to log power so tok/s per watt is visible.

Backends:
  openai  -> POST {url}/v1/completions   (vLLM, llama-server, Ollama /v1)
  sglang  -> POST {url}/generate         (SGLang native)

Example:
  python3 bench/llm_decode_bench.py --url http://127.0.0.1:30000 --backend sglang \
      --model qwen3.8-27b --label solospec --runs 3 --max-tokens 256 --out results.jsonl
"""
import argparse, glob, json, statistics, threading, time, urllib.request

PROMPTS = {
    "code": "Write a Python function that parses an INA3221 hwmon directory into a dict of rail -> watts, with type hints and a docstring.",
    "code2": "Implement an LRU cache in Python with O(1) get/put and unit tests using pytest.",
    "chat": "Explain in plain words why LLM decoding on a Jetson is memory-bandwidth bound.",
    "json": "Return a JSON array of 10 objects with fields id, name, vram_gb for popular local LLMs.",
}


def post(url, payload, timeout=600):
    req = urllib.request.Request(url, json.dumps(payload).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def one_request(a, prompt):
    """Returns (completion_tokens, total_seconds, decode_seconds or None)."""
    t0 = time.perf_counter()
    if a.backend == "openai":
        body = {"model": a.model, "prompt": prompt, "max_tokens": a.max_tokens,
                "temperature": a.temperature, "stream": True,
                "stream_options": {"include_usage": True}}
        req = urllib.request.Request(a.url.rstrip("/") + "/v1/completions", json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
        n_chunks, usage_n, t_first = 0, None, None
        with urllib.request.urlopen(req, timeout=600) as r:
            for raw in r:
                line = raw.decode().strip()
                if not line.startswith("data:") or line == "data: [DONE]":
                    continue
                ev = json.loads(line[5:])
                if ev.get("usage"):
                    usage_n = ev["usage"]["completion_tokens"]
                if ev.get("choices") and ev["choices"][0].get("text"):
                    n_chunks += 1
                    if t_first is None:
                        t_first = time.perf_counter()
        t1 = time.perf_counter()
        n = usage_n if usage_n is not None else n_chunks
        dec = (t1 - t_first) if t_first is not None and n > 1 else None
        return n, t1 - t0, dec
    out = post(a.url.rstrip("/") + "/generate", {"text": prompt, "sampling_params": {
        "max_new_tokens": a.max_tokens, "temperature": a.temperature}})
    return out["meta_info"]["completion_tokens"], time.perf_counter() - t0, None


def power_w():
    """Sum of INA3221 rail power in W (Jetson), or None."""
    total, seen = 0.0, False
    for d in glob.glob("/sys/bus/i2c/drivers/ina3221/*/hwmon/hwmon*"):
        for f in glob.glob(d + "/curr*_input"):
            try:
                i = f.rsplit("curr", 1)[1].split("_")[0]
                ma = int(open(f).read()); mv = int(open(d + f"/in{i}_input").read())
                total += ma * mv / 1e6; seen = True
            except Exception:
                pass
    return total if seen else None


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--url", required=True)
    p.add_argument("--backend", choices=["openai", "sglang"], default="openai")
    p.add_argument("--model", default="default")
    p.add_argument("--label", required=True, help="e.g. baseline-int4 or solospec-fp8")
    p.add_argument("--runs", type=int, default=3)
    p.add_argument("--max-tokens", type=int, default=256)
    p.add_argument("--temperature", type=float, default=0.0)
    p.add_argument("--out", default=None, help="append JSON lines here")
    a = p.parse_args()

    watts, stop = [], threading.Event()

    def sampler():
        while not stop.is_set():
            w = power_w()
            if w is not None:
                watts.append(w)
            time.sleep(0.25)
    one_request(a, "Say hello.")  # warm-up (graph capture, cache); not measured, not power-sampled
    threading.Thread(target=sampler, daemon=True).start()
    rows = []
    for name, prompt in PROMPTS.items():
        rates, dec_rates = [], []
        for _ in range(a.runs):
            n, dt, dec = one_request(a, prompt)
            rates.append(n / dt)
            if dec:
                dec_rates.append((n - 1) / dec)
        row = {"prompt": name, "tok_s_median": statistics.median(rates), "tok_s_runs": rates}
        if dec_rates:
            row["decode_tok_s_median"] = statistics.median(dec_rates)
        rows.append(row)
        print(f"{a.label:24s} {name:6s} e2e {row['tok_s_median']:7.1f} tok/s"
              + (f" | decode {row['decode_tok_s_median']:7.1f} tok/s" if dec_rates else ""))
    stop.set()
    allmed = statistics.geometric_mean([r["tok_s_median"] for r in rows])
    decs = [r["decode_tok_s_median"] for r in rows if "decode_tok_s_median" in r]
    dec_geo = statistics.geometric_mean(decs) if len(decs) == len(rows) else None
    avg_w = statistics.mean(watts) if watts else None
    summary = {"label": a.label, "backend": a.backend, "geomean_tok_s": allmed, "geomean_decode_tok_s": dec_geo,
               "avg_rail_w": avg_w, "tok_s_per_w": (allmed / avg_w) if avg_w else None,
               "temperature": a.temperature, "max_tokens": a.max_tokens, "rows": rows,
               "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    print(f"GEOMEAN e2e {allmed:.1f} tok/s" + (f" | decode {dec_geo:.1f} tok/s" if dec_geo else "") + (f" | avg {avg_w:.1f} W | {allmed/avg_w:.2f} tok/s/W" if avg_w else ""))
    if a.out:
        with open(a.out, "a") as f:
            f.write(json.dumps(summary) + "\n")


if __name__ == "__main__":
    main()
