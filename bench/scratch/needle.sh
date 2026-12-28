#!/usr/bin/env bash
# Stock score, LoRA on the existing tool rows, tuned score.
set -eu
cd "$(dirname "$0")"
export CACTUS_TELEMETRY=0 DO_NOT_TRACK=1 XLA_PYTHON_CLIENT_PREALLOCATE=false
export PYTHONPATH="$HOME/ndn-bench/tiny" HF_HUB_DISABLE_PROGRESS_BARS=1
py="$HOME/venvs/needle/bin/python"
[ -f needle3.safetensors ] || curl -fsSL -o needle3.safetensors https://huggingface.co/Cactus-Compute/needle3/resolve/main/checkpoints/needle3.safetensors
"$py" needle.py data
"$py" needle.py eval
"$HOME/venvs/needle/bin/cactus" finetune needle_train.jsonl --checkpoint needle3.safetensors --epochs "${1:-10}" --out needle_lora.safetensors
"$py" needle.py eval --lora needle_lora.safetensors
