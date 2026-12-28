#!/usr/bin/env bash
# Train, convert and test one tiny model.
#   finetune.sh <name> <hf-base> <ollama-tag-to-copy-template-from> <epochs>
# epochs 0 = convert the untouched weights, as the control for the tuned run.
set -eu
cd "$(dirname "$0")"
name=$1 base=$2 tag=$3 epochs=$4
py="$HOME/venvs/tiny/bin/python"
export HF_HUB_DISABLE_PROGRESS_BARS=1 PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
export OLLAMA_HOST=127.0.0.1:11500 OLLAMA_MODELS="$HOME/ndn-bench/tiny/models"
export OLLAMA_MAX_LOADED_MODELS=1 OLLAMA_NUM_PARALLEL=1 OLLAMA_CONTEXT_LENGTH=8192
export OLLAMA_FLASH_ATTENTION=1 OLLAMA_KV_CACHE_TYPE=q8_0

free_mb=$(awk '/MemAvailable/{print int($2/1024)}' /proc/meminfo)
[ "$free_mb" -lt 5800 ] && { echo "only ${free_mb} MB free, not training"; exit 1; }
"$py" train.py --base "$base" --out "out/$name" --epochs "$epochs"
"$py" "$HOME/llama.cpp-new/convert_hf_to_gguf.py" "out/$name" --outtype q8_0 --outfile "out/$name.gguf" 2>&1 | tail -2

/usr/bin/ollama serve >server.log 2>&1 &
server=$!
trap 'kill $server 2>/dev/null' EXIT
sleep 5
/usr/bin/ollama show --modelfile "$tag" | grep -vE '^(#|FROM|ADAPTER)' >"out/$name.body"
{ echo "FROM $PWD/out/$name.gguf"; cat "out/$name.body"; } >"out/$name.Modelfile"
/usr/bin/ollama create "shelter-$name" -f "out/$name.Modelfile" >/dev/null 2>&1
for cases in tasks tasks_hard; do
  "$py" bench.py --url http://127.0.0.1:11500 --models "shelter-$name" --cases "$cases" --out "results_$cases.json"
done
rm -rf "out/$name"   # merged HF copy; the gguf is what we keep
echo "DONE $name"
