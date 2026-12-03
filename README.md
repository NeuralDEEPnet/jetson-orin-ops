# jetson-orin-ops

Small, battle-tested scripts for running an NVIDIA Jetson AGX Orin as an always-on AI box on a **small power supply** —
built for a 64 GB AGX Orin running local LLMs, ComfyUI and 3D/design jobs on a 65 W USB-C charger.

| Folder | What it does |
|---|---|
| `power/ndn_power_guard.py` | **Watt limit** (default 60 W). Reads the INA3221 rail sensors 4×/s; over the limit it steps the GPU clock down, and at the lowest clock moves ComfyUI back to CPU mode. Steps back up when calm. |
| `power/install_gpu_cap.sh` | Root helper `ndn-gpu-cap <MHz>` with a hard ceiling, re-applied at boot, sudo-allowed for one user (only that helper). The guard steers it. |
| `firewall/install_firewall.sh` | nftables table of its own (Docker/Tailscale rules untouched): only SSH (rate-limited), Tailscale, mDNS, ping and the USB link come in. **Confirm within 60 s or it reverts**, so you can't lock yourself out. `--no-passwords` makes SSH key-only. |
| `bin/ndn-keep` | Keep a service alive **without root**: restart on exit with back-off, 5 MB log rotation. For cron `@reboot` when systemd user services aren't available. |
| `systemd/` | Example user units (power guard, ComfyUI safe mode). Needs `sudo loginctl enable-linger $USER` once. |
| `backup/jetson-backup.sh` | Fast backup to your PC: zstd tarball streamed over SSH, verified end to end, pip/crontab/Ollama snapshots, keeps the newest 14. |

## Quick start

```bash
git clone https://github.com/NeuralDEEPnet/jetson-orin-ops ~/jetson-orin-ops && cd ~/jetson-orin-ops
sudo bash power/install_gpu_cap.sh            # GPU clock helper, starts at 816 MHz
echo 60 > ~/.config/ndn/power_limit_w           # watt limit (mkdir -p ~/.config/ndn first)
echo 1122 > ~/.config/ndn/gpu_cap_mhz           # highest clock the guard may use
mkdir -p ~/.config/systemd/user && cp systemd/ndn-power-guard.service ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now ndn-power-guard
cat ~/.local/state/ndn-power-guard.json         # live watts, peak, current GPU cap
```

Firewall: `sudo bash firewall/install_firewall.sh` (then open a new SSH session and type `yes`).
Backup from Git Bash / Linux: `JETSON_HOST=user@jetson.local bash backup/jetson-backup.sh`.

## Why

On a 65 W supply an unrestricted fp16 matmul pulled ~65 W on the rails and froze the board. MAXN power mode stays on
(full CPU), only the GPU top clock is limited, and the guard closes the loop on the measured watts instead of guessing.
Rail watts are the module's own sensors: leave a few watts of headroom for the carrier board, fan and NVMe.

Tested on Jetson AGX Orin 64 GB, JetPack 7 (L4T R39), Ubuntu 24.04.

---
Designed and built by Neural Deep Net — [neuraldeep.net](https://neuraldeep.net)
