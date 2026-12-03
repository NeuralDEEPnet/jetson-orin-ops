#!/bin/bash
# NDN Orin firewall: drop everything coming in except SSH, Tailscale, mDNS, ping and the USB cable link.
# Designed by Neural Deep Net. Own nftables table (inet ndn_fw): Docker's and Tailscale's rules are not touched.
#   sudo bash install_firewall.sh                 install + start at boot (asks you to confirm, else reverts in 60 s)
#   sudo bash install_firewall.sh --no-passwords  also turn off SSH password logins (keys only)
#   sudo bash install_firewall.sh --undo          remove it
# Everything else (gallery :8090, ComfyUI :8188, Funnel, Orin Control) keeps working: those are reached over Tailscale.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Run me with sudo: sudo bash $0 $*"; exit 1; }
RULES=/etc/ndn/firewall.nft
UNIT=/etc/systemd/system/ndn-firewall.service

if [ "${1:-}" = "--undo" ]; then
  systemctl disable --now ndn-firewall 2>/dev/null || true
  nft delete table inet ndn_fw 2>/dev/null || true
  rm -f "$UNIT" "$RULES"; systemctl daemon-reload
  echo "firewall removed"; exit 0
fi

install -d -m 755 /etc/ndn
cat > "$RULES" <<'EOF'
table inet ndn_fw
delete table inet ndn_fw
table inet ndn_fw {
  chain input {
    type filter hook input priority filter; policy drop;
    ct state established,related accept
    ct state invalid drop
    iif lo accept
    iifname "tailscale0" accept                 # everything over Tailscale (gallery, ComfyUI, SSH, Funnel)
    iifname { "l4tbr0", "usb0", "usb1" } accept # USB cable link to a laptop
    meta l4proto { icmp, ipv6-icmp } accept     # ping, IPv6 neighbour discovery
    tcp dport 22 ct state new limit rate 20/minute burst 10 packets accept   # SSH (keys), rate-limited
    udp dport 41641 accept                      # Tailscale direct connections
    udp dport 5353 accept                       # mDNS (blink.local)
    udp dport 546 accept                        # DHCPv6 client
    counter comment "dropped"
  }
}
EOF
cat > "$UNIT" <<EOF
[Unit]
Description=NDN Orin firewall (nftables table inet ndn_fw)
Wants=network-pre.target
Before=network-pre.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/sbin/nft -f $RULES
ExecStop=/usr/sbin/nft delete table inet ndn_fw

[Install]
WantedBy=multi-user.target
EOF
nft -c -f "$RULES"
nft -f "$RULES"
echo "Firewall is ON. Open a NEW ssh session to the Orin now and check it works."
if read -r -t 60 -p "Type yes within 60 s to keep it (anything else or no answer = remove): " ans && [ "$ans" = yes ]; then
  systemctl daemon-reload; systemctl enable ndn-firewall >/dev/null
  echo "kept, and it starts at every boot. Undo: sudo bash $0 --undo"
else
  nft delete table inet ndn_fw; rm -f "$UNIT"; echo; echo "reverted: no firewall"; exit 1
fi

if [ "${1:-}" = "--no-passwords" ]; then
  echo -e "PasswordAuthentication no\nKbdInteractiveAuthentication no" > /etc/ssh/sshd_config.d/10-ndn-keys-only.conf
  sshd -t && systemctl reload ssh && echo "SSH: keys only (password logins off). Undo: sudo rm /etc/ssh/sshd_config.d/10-ndn-keys-only.conf && sudo systemctl reload ssh"
fi
