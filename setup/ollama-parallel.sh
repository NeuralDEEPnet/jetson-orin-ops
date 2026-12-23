#!/usr/bin/env bash
# Let Ollama serve 2 requests at once (about +35% total tok/s on the Orin, see docs/orin-frontier-roadmap.md) and
# tell the NDN gateway to send 2 at a time. Context per request becomes 16384 (Ollama multiplies it by the slot
# count, so total KV memory stays what it is today at 32768 x 1).
# Run as root:  sudo bash setup/ollama-parallel.sh        (restarts Ollama: the loaded model reloads, ~1 minute)
# Undo:         sudo bash setup/ollama-parallel.sh --undo
# Designed by Neural Deep Net.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run with sudo" >&2; exit 1; }

USER_NAME="${SUDO_USER:-ndn}"
UID_N="$(id -u "$USER_NAME")"
DROPIN=/etc/systemd/system/ollama.service.d/20-ndn-parallel.conf
GW="$(getent passwd "$USER_NAME" | cut -d: -f6)/.config/ndn/gateway.json"
BAK="$GW.bak-parallel"
UP="http://127.0.0.1:11434"

gw_set() {  # gw_set <slots>: change max_concurrent for the Ollama upstream, keep owner and mode
  python3 - "$GW" "$UP" "$1" <<'PY'
import json, os, sys
p, up, n = sys.argv[1], sys.argv[2], int(sys.argv[3])
st = os.stat(p); c = json.load(open(p))
c.setdefault("max_concurrent", {})[up] = n
tmp = p + ".tmp"
with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, st.st_mode & 0o777), "w") as f:
    json.dump(c, f, indent=1)
os.chown(tmp, st.st_uid, st.st_gid); os.replace(tmp, p)
print("gateway max_concurrent for Ollama =", n)
PY
  sudo -u "$USER_NAME" XDG_RUNTIME_DIR="/run/user/$UID_N" systemctl --user restart ndn-gateway
}

check() {
  sleep 3
  curl -s -m 120 127.0.0.1:11434/api/generate -d '{"model":"qwen4:35b-a3b-q4_K_M","prompt":"Say OK.","stream":false,"options":{"num_predict":2}}' >/dev/null && echo "ollama answers"
  ollama ps
  curl -s 127.0.0.1:8800/healthz | head -c 120; echo
}

if [ "${1:-}" = "--undo" ]; then
  rm -f "$DROPIN"; systemctl daemon-reload; systemctl restart ollama
  gw_set 1; check; echo "undone: Ollama back to 1 request at a time, 32768 context"; exit 0
fi

[ -f "$GW" ] && [ ! -f "$BAK" ] && cp -p "$GW" "$BAK"
mkdir -p "$(dirname "$DROPIN")"
cat > "$DROPIN" <<'CONF'
[Service]
Environment="OLLAMA_NUM_PARALLEL=2"
Environment="OLLAMA_CONTEXT_LENGTH=16384"
CONF
systemctl daemon-reload
systemctl restart ollama
sleep 2
gw_set 2
check
echo "done. Per-request context is now 16384; callers needing more must pass num_ctx (then only one slot fits)."
