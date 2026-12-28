#!/usr/bin/env bash
# Pull and test tiny models on a private Ollama (127.0.0.1:11500, own model dir),
# so the live service and its settings are never touched. Stops the server on exit.
set -u
cd "$(dirname "$0")"
export OLLAMA_HOST=127.0.0.1:11500 OLLAMA_MODELS="$HOME/ndn-bench/tiny/models"
export OLLAMA_MAX_LOADED_MODELS=1 OLLAMA_NUM_PARALLEL=1 OLLAMA_CONTEXT_LENGTH=8192
export OLLAMA_FLASH_ATTENTION=1 OLLAMA_KV_CACHE_TYPE=q8_0
mkdir -p "$OLLAMA_MODELS"
/usr/bin/ollama serve >server.log 2>&1 &
server=$!
trap 'kill $server 2>/dev/null' EXIT
sleep 5
kill -0 $server 2>/dev/null || { echo "server failed"; tail -5 server.log; exit 1; }
for m in "$@"; do
  # Stop rather than squeeze the live model: need 8 GB free before each one.
  free_mb=$(awk '/MemAvailable/{print int($2/1024)}' /proc/meminfo)
  [ "$free_mb" -lt 8000 ] && { echo "only ${free_mb} MB free, stopping"; break; }
  echo "== $m (free ${free_mb} MB)"
  timeout 1200 /usr/bin/ollama pull "$m" >pull.log 2>&1 || { echo "pull failed: $(tail -c 300 pull.log)"; continue; }
  timeout 1500 python3 bench.py --url http://127.0.0.1:11500 --models "$m" --out results.json
done
echo ALL DONE
