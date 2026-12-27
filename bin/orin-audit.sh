#!/usr/bin/env bash
# orin-audit: read-only snapshot of a Jetson AGX Orin (power, thermals, memory, services, models).
# Needs no root, changes nothing. Designed by Neural Deep Net.
set -u
sec() { printf '\n== %s ==\n' "$1"; }
sec "Board";    cat /etc/nv_tegra_release 2>/dev/null | head -1; uname -r; nvpmodel -q 2>/dev/null | head -2
sec "Power";    cat ~/.config/ndn/power_limit_w /etc/ndn/gpu_ceiling_mhz 2>/dev/null | paste -sd' ' ; \
                cat /sys/devices/platform/bus@0/17000000.gpu/devfreq/17000000.gpu/cur_freq 2>/dev/null
                cat ~/.local/state/ndn-power-guard.json 2>/dev/null
sec "Thermals"; for z in /sys/class/thermal/thermal_zone*; do printf '%s %s\n' "$(cat $z/type)" "$(( $(cat $z/temp) / 1000 )) C"; done
sec "Memory";   free -h; swapon --show; echo "swappiness $(cat /proc/sys/vm/swappiness)"
                ps -eo rss,comm,args --sort=-rss | head -6 | cut -c1-140
sec "Disk";     df -h / | tail -1
sec "Services"; systemctl list-units --type=service --state=running --no-pager 2>/dev/null | grep -Ei 'ollama|docker|tailscale|nvfan' || true
                systemctl --user list-units --type=service --state=running --no-pager 2>/dev/null | grep -i ndn || true
sec "Ports";    ss -ltn 2>/dev/null | awk 'NR>1{print $4}' | sort -u
sec "Models";   ollama ps 2>/dev/null; ollama list 2>/dev/null
