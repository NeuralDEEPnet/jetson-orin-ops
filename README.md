# jetson-orin-ops

Small, battle-tested scripts for running an NVIDIA Jetson AGX Orin as an always-on AI box on a **small power supply** —
built for a 64 GB AGX Orin running local LLMs, ComfyUI and 3D/design jobs. The scripts were written for a 65 W USB-C charger; the NDN node now runs on a 100 W PD supply (see "Current NDN settings" below).

| Folder | What it does |
|---|---|
| `power/ndn_power_guard.py` | **Watt limit** (default 60 W). Reads the INA3221 rail sensors 4×/s; over the limit it steps the GPU clock down, and at the lowest clock moves ComfyUI back to CPU mode. Steps back up when calm. |
| `power/install_gpu_cap.sh` | Root helper `ndn-gpu-cap <MHz>` with a hard ceiling, re-applied at boot, sudo-allowed for one user (only that helper). The guard steers it. |
| `firewall/install_firewall.sh` | iptables-nft chain of its own (`NDN-IN`, IPv4 + IPv6; Docker/Tailscale rules untouched), using `-m conntrack`, so it works on Jetson kernels without nftables `ct` support. Only SSH (rate-limited per source), Tailscale, mDNS, ping and the USB link come in; extra LAN ports via `/etc/ndn/firewall.conf`. **A systemd timer reverts it after 90 s unless you confirm**, even if your SSH session drops, so you can't lock yourself out. `--no-passwords` makes SSH key-only; `sudo ndn-firewall status` shows counters. |
| `gateway/` | The NDN gateway: authenticated OpenAI-compatible front door for local models, with optional **cloud spillover under a hard $200/month cap** and an 80% alert. See `gateway/README.md`. |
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

Firewall: `sudo bash firewall/install_firewall.sh` (then open a new SSH session, check it works, and type `yes` in the first one).
Backup from Git Bash / Linux: `JETSON_HOST=user@jetson.local bash backup/jetson-backup.sh`.

## Current NDN settings (Dec 2026)

100 W USB-C PD supply, MAXN, GPU ceiling 1301 MHz (dynamic 306-1300 MHz), guard limit 88 W on the rails
(`~/.config/ndn/power_limit_w`). A 10 minute soak (fp16 matmul plus 11 CPU cores) peaked at 77 W on the rails, Tj 75 C.
The 60 W / 1122 MHz defaults below are the safe values for a 65 W charger. Memory safety (zram, earlyoom, Ollama flash
attention and q8 KV cache): `sudo bash setup/orin-memory-safety.sh`. Read-only health snapshot: `bin/orin-audit.sh`.
Plan and measurements: `docs/orin-frontier-roadmap.md`.

## Why

On a 65 W supply an unrestricted fp16 matmul pulled ~65 W on the rails and froze the board. MAXN power mode stays on
(full CPU), only the GPU top clock is limited, and the guard closes the loop on the measured watts instead of guessing.
Rail watts are the module's own sensors: leave a few watts of headroom for the carrier board, fan and NVMe.

Tested on Jetson AGX Orin 64 GB, JetPack 7 (L4T R39), Ubuntu 24.04.

---
Designed and built by Neural Deep Net — [neuraldeep.net](https://neuraldeep.net)
