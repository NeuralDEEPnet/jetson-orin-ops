# Tiny models from scratch

Results: [docs/scratch-tiny-llms.md](../../docs/scratch-tiny-llms.md).

Run on the Orin from `~/ndn-bench/scratch`. The test cases, the first training
set and the earlier LLM results come from `~/ndn-bench/tiny` (`bench/tiny`).

| File | What it does |
|---|---|
| `gen2.sh`, `gen2.py` | More training messages from a small model on a private Ollama (127.0.0.1:11501); stops when memory runs low |
| `scratch.py` | Trains and scores the n-gram, from-scratch Transformer and e5 models |
| `cascade.py` | n-gram answers when sure, LLM otherwise |
| `needle.sh`, `needle.py` | Needle 3 on the tool cases, stock and LoRA (venv `~/venvs/needle`, `cactus-compute[train]`, `jax[cuda13]`) |

`scratch.py` needs `PYTHONPATH=$HOME/ndn-bench/tiny` and `--extra gen2.jsonl`.
