#!/bin/bash
# NDN: cap the Orin GPU clock so the whole board stays inside a 60 W budget on the 65 W charger.
# Power mode stays MAXN; only the GPU's top clock is limited (CPU unchanged).
# Installs:
#   /usr/local/sbin/ndn-gpu-cap      root-owned helper: ndn-gpu-cap <MHz> | status | apply  (hard ceiling inside)
#   /etc/ndn/gpu_cap_mhz             the chosen cap (starts at 816 MHz, conservative)
#   ndn-gpu-cap.service              re-applies the cap at every boot
#   /etc/sudoers.d/ndn-gpu-cap       lets the user who ran sudo run ONLY that helper without a password
# Undo: sudo systemctl disable --now ndn-gpu-cap; sudo rm /usr/local/sbin/ndn-gpu-cap /etc/sudoers.d/ndn-gpu-cap \
#       /etc/systemd/system/ndn-gpu-cap.service; then reboot (or write 1300500000 to the GPU max_freq).
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Run me with sudo: sudo bash $0"; exit 1; }
install -d -m 755 /etc/ndn

cat > /usr/local/sbin/ndn-gpu-cap <<'EOS'
#!/bin/bash
# ndn-gpu-cap <MHz> | status | apply  — set the GPU max clock (devfreq) within a hard ceiling.
set -euo pipefail
CEIL=1122                      # never above this, whoever asks (1300 MHz froze the board on 65 W)
DEV=/sys/class/devfreq/17000000.gpu
CONF=/etc/ndn/gpu_cap_mhz
case "${1:-status}" in
  status) echo "cap_mhz=$(cat $CONF 2>/dev/null || echo none) max_freq_hz=$(cat $DEV/max_freq) cur_freq_hz=$(cat $DEV/cur_freq) ceiling_mhz=$CEIL"; exit 0;;
  apply)  MHZ=$(cat $CONF 2>/dev/null || echo 816);;
  *)      MHZ="$1";;
esac
[[ "$MHZ" =~ ^[0-9]+$ ]] || { echo "MHz must be an integer"; exit 2; }
(( MHZ >= 306 && MHZ <= CEIL )) || { echo "refused: $MHZ MHz is outside 306..$CEIL"; exit 2; }
HZ=0
for f in $(cat $DEV/available_frequencies); do
  if (( f <= MHZ * 1000000 && f > HZ )); then HZ=$f; fi
done
(( HZ > 0 )) || { echo "no GPU frequency at or below $MHZ MHz"; exit 2; }
echo "$HZ" > "$DEV/max_freq"
echo "$MHZ" > "$CONF"
echo "GPU max clock now $((HZ / 1000000)) MHz (requested $MHZ, ceiling $CEIL)"
EOS
chown root:root /usr/local/sbin/ndn-gpu-cap
chmod 755 /usr/local/sbin/ndn-gpu-cap
[ -f /etc/ndn/gpu_cap_mhz ] || echo 816 > /etc/ndn/gpu_cap_mhz

cat > /etc/systemd/system/ndn-gpu-cap.service <<'EOS'
[Unit]
Description=NDN GPU clock cap (keeps the Orin inside its power supply)
After=nvpmodel.service multi-user.target

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/ndn-gpu-cap apply

[Install]
WantedBy=multi-user.target
EOS
systemctl daemon-reload
systemctl enable --now ndn-gpu-cap.service

echo "${SUDO_USER:?run with sudo from your normal user} ALL=(root) NOPASSWD: /usr/local/sbin/ndn-gpu-cap" > /etc/sudoers.d/ndn-gpu-cap
chmod 440 /etc/sudoers.d/ndn-gpu-cap
visudo -cf /etc/sudoers.d/ndn-gpu-cap
/usr/local/sbin/ndn-gpu-cap status
echo "Done. Power mode is still: $(nvpmodel -q 2>/dev/null | head -1)"
