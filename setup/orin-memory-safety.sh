#!/usr/bin/env bash
# Memory safety net for a Jetson AGX Orin 64 GB (unified memory, no swap by default).
#   1. 16 GiB compressed swap (zram, zstd) via systemd-zram-generator, high priority
#   2. earlyoom: kills ComfyUI-style `python` first, never Ollama / llama-server / Orin Control / sshd
#   3. Ollama drop-in: flash attention + q8_0 KV cache (restart only with --restart-ollama)
# Run as root:  sudo bash setup/orin-memory-safety.sh [--restart-ollama]
# Undo:         sudo bash setup/orin-memory-safety.sh --undo
# Designed by Neural Deep Net.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run with sudo" >&2; exit 1; }

ZRAM_CONF=/etc/systemd/zram-generator.conf
OLLAMA_DROPIN=/etc/systemd/system/ollama.service.d/10-ndn-perf.conf
OOM_CONF=/etc/default/earlyoom

if [ "${1:-}" = "--undo" ]; then
  rm -f "$ZRAM_CONF" "$OLLAMA_DROPIN"
  systemctl disable --now earlyoom 2>/dev/null || true
  systemctl daemon-reload
  swapoff /dev/zram0 2>/dev/null || true
  echo "undone; Ollama keeps its current settings until it is restarted"; exit 0
fi

modprobe zram || { echo "kernel has no zram module; stop here" >&2; exit 1; }
DEBIAN_FRONTEND=noninteractive apt-get install -y systemd-zram-generator earlyoom

cat > "$ZRAM_CONF" <<'CONF'
[zram0]
zram-size = 16384
compression-algorithm = zstd
swap-priority = 100
CONF

# ComfyUI's interpreter is named `python`; the other NDN services run as `python3`.
cat > "$OOM_CONF" <<'CONF'
EARLYOOM_ARGS="-r 3600 -m 4 -s 10 --prefer '^python$' --avoid '^(ollama|llama-server|python3|tailscaled|sshd|systemd)$'"
CONF

mkdir -p "$(dirname "$OLLAMA_DROPIN")"
cat > "$OLLAMA_DROPIN" <<'CONF'
[Service]
Environment="OLLAMA_FLASH_ATTENTION=1"
Environment="OLLAMA_KV_CACHE_TYPE=q8_0"
CONF

echo 10 > /proc/sys/vm/swappiness
echo "vm.swappiness=10" > /etc/sysctl.d/60-ndn-swappiness.conf
systemctl daemon-reload
systemctl restart systemd-zram-setup@zram0.service
systemctl enable --now earlyoom
swapon --show; free -h | sed -n 1,3p; systemctl is-active earlyoom

if [ "${1:-}" = "--restart-ollama" ]; then systemctl restart ollama; echo "ollama restarted"
else echo "Ollama drop-in written; takes effect at the next 'sudo systemctl restart ollama'"; fi
