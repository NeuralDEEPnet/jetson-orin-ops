#!/usr/bin/env bash
# Generate data against a private Ollama on 127.0.0.1:11501 (stopped on exit).
set -eu
cd "$(dirname "$0")"
export OLLAMA_HOST=127.0.0.1:11501 OLLAMA_MODELS="$HOME/ndn-bench/tiny/models"
export OLLAMA_MAX_LOADED_MODELS=1 OLLAMA_NUM_PARALLEL=2 OLLAMA_CONTEXT_LENGTH=2048
export OLLAMA_FLASH_ATTENTION=1 OLLAMA_KV_CACHE_TYPE=q8_0 LLAMA_ARG_CACHE_RAM=0
free_mb=$(awk '/MemAvailable/{print int($2/1024)}' /proc/meminfo)
[ "$free_mb" -lt 6000 ] && { echo "only ${free_mb} MB free, not starting"; exit 1; }
/usr/bin/ollama serve >server.log 2>&1 &
server=$!
trap 'kill $server 2>/dev/null' EXIT
sleep 5
kill -0 $server || { echo "server failed"; tail -5 server.log; exit 1; }
PYTHONPATH="$HOME/ndn-bench/tiny" python3 gen2.py "$@" &
job=$!
trap 'kill $job $server 2>/dev/null' EXIT
# The live model shares this memory: give up rather than squeeze it.
while kill -0 $job 2>/dev/null; do
  free_mb=$(awk '/MemAvailable/{print int($2/1024)}' /proc/meminfo)
  [ "$free_mb" -lt 3000 ] && { echo "stopping: only ${free_mb} MB free"; break; }
  sleep 10
done
