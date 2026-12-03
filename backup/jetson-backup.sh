#!/usr/bin/env bash
# Fast backup of a Jetson (or any Linux box) home folder to this PC: a zstd tarball streamed over SSH,
# checked end to end, with pip/crontab/Ollama snapshots and the newest $KEEP archives kept.
# Designed by Neural Deep Net. Works from Git Bash on Windows (verifies with Windows' own tar.exe) or from Linux/macOS.
#
#   JETSON_HOST=user@host bash jetson-backup.sh
# Optional: SSH_KEY=~/.ssh/id_ed25519  DEST=~/JetsonBackup  KEEP=14  VENVS="venv1 venv2"  EXTRA_EXCLUDES="./big ./data"
# The archive holds whatever is in the home folder, secrets included: keep it on the PC, never in git.
set -euo pipefail
HOST="${JETSON_HOST:?set JETSON_HOST=user@host}"
KEY="${SSH_KEY:-$HOME/.ssh/id_ed25519}"
DEST="${DEST:-$HOME/JetsonBackup}"
KEEP="${KEEP:-14}"
VENVS="${VENVS:-}"
STAMP="$(date +%Y%m%d-%H%M%S)"
OUT="$DEST/jetson-$STAMP.tar.zst"
SSH=(ssh -i "$KEY" -o BatchMode=yes -o ConnectTimeout=10 "$HOST")
mkdir -p "$DEST"
echo "== backup -> $OUT"

# 1. things that do not live in files: crontab, pip freezes, Ollama models, model folder sizes
"${SSH[@]}" "set -e; M=~/.backup-meta; mkdir -p \$M; crontab -l > \$M/crontab.txt 2>/dev/null || true
  for v in $VENVS; do [ -x ~/\$v/bin/python ] && ~/\$v/bin/python -m pip freeze > \$M/pip-\$(echo \$v | tr / _).txt 2>/dev/null || true; done
  ollama list > \$M/ollama-models.txt 2>/dev/null || true
  du -sh ~/models ~/.cache/huggingface 2>/dev/null > \$M/model-sizes.txt || true
  date -u +%FT%TZ > \$M/taken-at.txt"

# 2. stream the tarball (nothing temporary is written on the Jetson); skip what can be re-downloaded or rebuilt
EXC="--exclude=./models --exclude=./.cache --exclude=./.local --exclude=./snap --exclude=*/__pycache__ --exclude=*.pyc --exclude=*/.venv"
for v in $VENVS ${EXTRA_EXCLUDES:-}; do EXC="$EXC --exclude=./${v#./}"; done
"${SSH[@]}" "cd ~ && tar --warning=no-file-changed -cf - $EXC . 2>/dev/null | zstd -T0 -3 -q -c" > "$OUT.part"
mv -f "$OUT.part" "$OUT"

# 3. verify: the archive opens end to end (Windows tar.exe is bsdtar and reads zstd)
if [ -x /c/Windows/System32/tar.exe ]; then COUNT=$(/c/Windows/System32/tar.exe -tf "$(cygpath -w "$OUT")" | wc -l)
else COUNT=$(zstd -dc "$OUT" | tar -tf - | wc -l); fi
[ "$COUNT" -gt 10 ] || { echo "!! backup looks wrong ($COUNT entries)"; exit 1; }
sha256sum "$OUT" | sed "s#$DEST/##" > "$OUT.sha256"
echo "== ok: $COUNT entries, $(du -h "$OUT" | cut -f1)"

# 4. keep the newest $KEEP
ls -1t "$DEST"/jetson-*.tar.zst 2>/dev/null | tail -n +$((KEEP + 1)) | while read -r old; do rm -f -- "$old" "$old.sha256"; done
echo "== restore one folder:  tar -xf $(basename "$OUT") ./some-folder"
