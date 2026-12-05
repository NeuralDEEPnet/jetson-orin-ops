#!/bin/bash
# NDN Orin firewall: drop everything coming in except SSH, Tailscale, mDNS, ping and the USB cable link.
# Designed by Neural Deep Net.
#
# Uses iptables-nft with `-m conntrack` (works on Jetson L4T kernels that lack nftables `ct` support, CONFIG_NFT_CT=n).
# Everything lives in its own chain NDN-IN (IPv4 + IPv6) jumped to from INPUT: Docker's and Tailscale's rules are untouched.
#
#   sudo bash install_firewall.sh                 install, turn on, start at every boot.
#                                                 Reverts by itself after 90 s unless you confirm from a NEW ssh session,
#                                                 even if your current session is cut off.
#   sudo bash install_firewall.sh --no-passwords  same, and turn off SSH password logins (keys only)
#   sudo bash install_firewall.sh --undo          remove it completely
#   sudo ndn-firewall status                      show the active rules and drop counters
#
# Settings (optional): /etc/ndn/firewall.conf (a firewall.conf next to this script is copied there on install), e.g.
#   TRUSTED_IFACES="tailscale0 l4tbr0 usb0 usb1"  # all traffic accepted on these
#   LAN_TCP_PORTS="8080 11434@192.168.8.18"       # extra TCP ports open to the LAN; port@IPv4 = only from that address
#   LAN_UDP_PORTS=""
# Gallery :8090, ComfyUI :8188, Funnel and Orin Control keep working: they are reached over Tailscale.
set -euo pipefail
SELF=/usr/local/sbin/ndn-firewall
UNIT=/etc/systemd/system/ndn-firewall.service
CONF=/etc/ndn/firewall.conf
CHAIN=NDN-IN
TRUSTED_IFACES="tailscale0 l4tbr0 usb0 usb1"
LAN_TCP_PORTS=""
LAN_UDP_PORTS=""
[ -f "$CONF" ] && . "$CONF"

both() { iptables-nft -w "$@"; ip6tables-nft -w "$@"; }

fw_remove() {
  for ipt in iptables-nft ip6tables-nft; do
    while $ipt -w -D INPUT -j $CHAIN 2>/dev/null; do :; done
    $ipt -w -F $CHAIN 2>/dev/null || true
    $ipt -w -X $CHAIN 2>/dev/null || true
  done
}

fw_apply() {
  # build the whole chain first, hook it into INPUT last, so there is never a half-built ruleset in the path
  for ipt in iptables-nft ip6tables-nft; do $ipt -w -N $CHAIN 2>/dev/null || $ipt -w -F $CHAIN; done
  both -A $CHAIN -i lo -j ACCEPT
  both -A $CHAIN -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
  both -A $CHAIN -m conntrack --ctstate INVALID -j DROP
  for i in $TRUSTED_IFACES; do both -A $CHAIN -i "$i" -j ACCEPT; done
  iptables-nft  -w -A $CHAIN -p icmp -j ACCEPT                         # ping
  ip6tables-nft -w -A $CHAIN -p ipv6-icmp -j ACCEPT                    # ping + neighbour discovery (IPv6 needs it)
  # SSH (keys), at most 20 new connections a minute per source address: a scanner can't lock out the backup job
  both -A $CHAIN -p tcp --dport 22 -m conntrack --ctstate NEW \
       -m hashlimit --hashlimit-upto 20/min --hashlimit-burst 10 --hashlimit-mode srcip --hashlimit-name ndn_ssh -j ACCEPT
  both -A $CHAIN -p udp --dport 41641 -j ACCEPT                        # Tailscale direct connections
  both -A $CHAIN -p udp --dport 5353 -j ACCEPT                         # mDNS (blink.local, orin.local)
  ip6tables-nft -w -A $CHAIN -p udp --dport 546 -j ACCEPT              # DHCPv6 client
  for proto in tcp udp; do
    if [ $proto = tcp ]; then list=$LAN_TCP_PORTS; else list=$LAN_UDP_PORTS; fi
    for p in $list; do
      case "$p" in
        *@*) iptables-nft -w -A $CHAIN -p $proto -s "${p#*@}" --dport "${p%@*}" -j ACCEPT ;;   # one IPv4 source only
        *)   both -A $CHAIN -p $proto --dport "$p" -j ACCEPT ;;
      esac
    done
  done
  both -A $CHAIN -m comment --comment "ndn dropped" -j DROP
  for ipt in iptables-nft ip6tables-nft; do
    $ipt -w -C INPUT -j $CHAIN 2>/dev/null || $ipt -w -I INPUT 1 -j $CHAIN
  done
}

fw_status() {
  for ipt in iptables-nft ip6tables-nft; do echo "== $ipt"; $ipt -w -L $CHAIN -v -n --line-numbers 2>/dev/null || echo "(off)"; done
}

case "${1:-}" in
  --apply)  fw_apply; exit 0 ;;   # used by the systemd unit
  --remove) fw_remove; exit 0 ;;
  status)   fw_status; exit 0 ;;
esac

[ "$(id -u)" = 0 ] || { echo "Run me with sudo: sudo bash $0 $*"; exit 1; }

if [ "${1:-}" = "--undo" ]; then
  systemctl disable --now ndn-firewall 2>/dev/null || true
  fw_remove
  rm -f "$UNIT" "$SELF"; systemctl daemon-reload
  echo "firewall removed"; exit 0
fi

command -v iptables-nft >/dev/null && command -v ip6tables-nft >/dev/null || { echo "needs iptables-nft (apt install iptables)"; exit 1; }

# leftovers of the old nftables version (never loaded on kernels without nft ct support)
nft delete table inet ndn_fw 2>/dev/null || true
rm -f /etc/ndn/firewall.nft

install -d -m 755 /etc/ndn
HERE=$(dirname "$(readlink -f "$0")")
if [ -f "$HERE/firewall.conf" ] && [ ! -f "$CONF" ]; then install -m 644 "$HERE/firewall.conf" "$CONF"; . "$CONF"; fi
install -m 755 "$(readlink -f "$0")" "$SELF"
cat > "$UNIT" <<EOF
[Unit]
Description=NDN firewall (iptables-nft chain $CHAIN, IPv4 + IPv6)
Wants=network-pre.target
Before=network-pre.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=$SELF --apply
ExecStop=$SELF --remove

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload

# safety net first: a timer that removes the firewall in 90 s, independent of this shell
systemctl stop ndn-firewall-revert.timer 2>/dev/null || true
systemd-run --quiet --unit=ndn-firewall-revert --on-active=90s "$SELF" --remove

fw_apply
echo "Firewall is ON (auto-revert in 90 s). Open a NEW ssh session to this machine now and check it works."
if read -r -t 80 -p "Type yes within 80 s to keep it: " ans && [ "$ans" = yes ]; then
  systemctl stop ndn-firewall-revert.timer 2>/dev/null || true
  systemctl enable --now ndn-firewall >/dev/null
  echo "kept, and it starts at every boot. Status: sudo ndn-firewall status   Undo: sudo bash $0 --undo"
else
  systemctl stop ndn-firewall-revert.timer 2>/dev/null || true
  fw_remove; echo; echo "reverted: no firewall"; exit 1
fi

if [ "${1:-}" = "--no-passwords" ]; then
  echo -e "PasswordAuthentication no\nKbdInteractiveAuthentication no" > /etc/ssh/sshd_config.d/10-ndn-keys-only.conf
  sshd -t && systemctl reload ssh && echo "SSH: keys only (password logins off). Undo: sudo rm /etc/ssh/sshd_config.d/10-ndn-keys-only.conf && sudo systemctl reload ssh"
fi
