# Tiny model tests for AI Shelter

Results and recommendation: [docs/shelter-tiny-llms.md](../../docs/shelter-tiny-llms.md).

Run on the Orin from `~/ndn-bench/tiny`, against a private Ollama on
`127.0.0.1:11500` with its own model directory, so the live server is not touched.

| File | What it does |
|---|---|
| `tasks.py`, `tasks_hard.py` | The two hand-written test sets (68 and 54 cases) |
| `bench.py` | Scores models on a set: `python bench.py --url http://127.0.0.1:11500 --models <tag>` |
| `run.sh`, `next.sh` | Pull and test the shortlist |
| `gen.py` | Writes training data with the live Qwen4 (no test cases shown) |
| `train.py`, `finetune.sh` | LoRA, merge, Q8 GGUF, test: `finetune.sh <name> <hf-base> <ollama-tag> <epochs>` |

`gen.py` sends many long requests to the live model and fills its prompt cache
(up to 8 GB of memory until the model reloads). Run it when the board is quiet.
