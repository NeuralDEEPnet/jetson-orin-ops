#!/usr/bin/env bash
# Harder test set for every stock model, the big model as reference, then training data.
set -u
cd "$(dirname "$0")"
export OLLAMA_HOST=127.0.0.1:11500 OLLAMA_MODELS="$HOME/ndn-bench/tiny/models"
export OLLAMA_MAX_LOADED_MODELS=1 OLLAMA_NUM_PARALLEL=1 OLLAMA_CONTEXT_LENGTH=8192
export OLLAMA_FLASH_ATTENTION=1 OLLAMA_KV_CACHE_TYPE=q8_0
/usr/bin/ollama serve >server.log 2>&1 &
server=$!
trap 'kill $server 2>/dev/null' EXIT
sleep 5
for m in $(/usr/bin/ollama list | awk 'NR>1 && $1 !~ /^shelter-/ {print $1}'); do
  timeout 1500 python3 bench.py --url http://127.0.0.1:11500 --models "$m" --cases tasks_hard --out results_tasks_hard.json
done
kill $server; wait $server 2>/dev/null
for cases in tasks tasks_hard; do
  timeout 1800 python3 bench.py --url http://127.0.0.1:11434 --models qwen4:35b-a3b-q4_K_M --cases "$cases" --out "results_$cases.json"
done
python3 gen.py
echo ALL DONE
