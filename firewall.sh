#!/bin/sh
# Container entrypoint, run as root. It loads an nftables ruleset into the
# container's own network namespace, then drops to the node user with no
# capabilities left at all and runs entrypoint.sh.
#
# Why: the Bash sandbox may reach any public host (allowedDomains "*" in
# managed-settings.json), and the Discord plugin's tools (download_file,
# net_probe, ssh) run in this same namespace. The firewall keeps all of them
# off the host machine, its LAN and other containers: every private, loopback
# (except lo itself), link-local, CGNAT, multicast and reserved destination is
# rejected, except the VM of ssh_exec (VM_SSH_HOST), NET_ALLOW, and port 53
# of the DNS servers in /etc/resolv.conf.
#
# The rules live in the container's network namespace, owned by the host's
# initial user namespace. After setpriv, nothing in the container holds
# CAP_NET_ADMIN there (bounding set emptied, no-new-privileges), so the bot
# cannot change them, not even from the user namespaces bubblewrap creates.
# If the ruleset cannot be loaded, the bot does not start.
set -eu

ip4_re='^[0-9]{1,3}(\.[0-9]{1,3}){3}(/[0-9]{1,2})?$'
ip6_re='^[0-9A-Fa-f:]*:[0-9A-Fa-f:.]*(/[0-9]{1,3})?$'

allow4=""
allow6=""
block4=""
block6=""
add() { # add LIST ADDR
  eval "cur=\${$1}"
  if [ -n "$cur" ]; then eval "$1=\"\$cur, \$2\""; else eval "$1=\"\$2\""; fi
}
classify() { # classify allow|block ADDR
  if printf '%s\n' "$2" | grep -Eq "$ip4_re"; then add "${1}4" "$2"
  elif printf '%s\n' "$2" | grep -Eq "$ip6_re"; then add "${1}6" "$2"
  else echo "firewall: not an IP address or CIDR: $2" >&2; exit 1
  fi
}

# The VM of ssh_exec / ssh_terminal: allowed even on a private network.
if [ -n "${VM_SSH_HOST:-}" ]; then
  vm_ips="$(getent ahosts "$VM_SSH_HOST" 2>/dev/null | awk '{print $1}' | sort -u)" || true
  if [ -z "$vm_ips" ]; then
    echo "firewall: cannot resolve VM_SSH_HOST=$VM_SSH_HOST" >&2
    exit 1
  fi
  for ip in $vm_ips; do classify allow "$ip"; done
fi
# DNS servers from resolv.conf (Docker copies the host's, which can be on the
# LAN): port 53 only. With compose's network it is 127.0.0.11, on lo.
dns4=""
dns6=""
for ip in $(awk '$1 == "nameserver" {print $2}' /etc/resolv.conf 2>/dev/null); do
  if printf '%s\n' "$ip" | grep -Eq "$ip4_re"; then add dns4 "$ip"
  elif printf '%s\n' "$ip" | grep -Eq "$ip6_re"; then add dns6 "$ip"
  fi
done
# Extra exceptions and extra blocks (e.g. this machine's public IP), from .env.
for ip in $(printf '%s' "${NET_ALLOW:-}" | tr ',' ' '); do classify allow "$ip"; done
for ip in $(printf '%s' "${NET_BLOCK:-}" | tr ',' ' '); do classify block "$ip"; done

{
  echo 'table inet claude_bot {'
  echo '  chain output {'
  echo '    type filter hook output priority 0; policy accept;'
  echo '    oif "lo" accept'
  [ -n "$allow4" ] && echo "    ip daddr { $allow4 } accept"
  [ -n "$allow6" ] && echo "    ip6 daddr { $allow6 } accept"
  [ -n "$dns4" ] && echo "    ip daddr { $dns4 } meta l4proto { tcp, udp } th dport 53 accept"
  [ -n "$dns6" ] && echo "    ip6 daddr { $dns6 } meta l4proto { tcp, udp } th dport 53 accept"
  echo '    ip daddr { 0.0.0.0/8, 10.0.0.0/8, 100.64.0.0/10, 127.0.0.0/8, 169.254.0.0/16, 172.16.0.0/12, 192.0.0.0/24, 192.168.0.0/16, 198.18.0.0/15, 224.0.0.0/4, 240.0.0.0/4 } reject'
  echo '    ip6 daddr { ::/127, ::ffff:0:0/96, 64:ff9b:1::/48, fc00::/7, fe80::/10, ff00::/8 } reject'
  [ -n "$block4" ] && echo "    ip daddr { $block4 } reject"
  [ -n "$block6" ] && echo "    ip6 daddr { $block6 } reject"
  echo '  }'
  echo '}'
} > /tmp/claude-bot.nft

if ! nft -f /tmp/claude-bot.nft; then
  echo "firewall: could not load the nftables rules (cap_add NET_ADMIN in compose.yaml?)" >&2
  exit 1
fi
rm -f /tmp/claude-bot.nft
echo "firewall: private and local networks blocked${allow4:+, allowed: $allow4}${allow6:+ $allow6}" >&2

# GPU for the town_render tool (compose.yaml devices: /dev/dri): node joins
# the group that owns the render node, whatever its number on this host.
# --init-groups alone would drop the group Docker's group_add gave root.
groups="--init-groups"
for dev in /dev/dri/renderD*; do
  if [ -c "$dev" ]; then
    groups="--groups=$(id -G node | tr ' ' ','),$(stat -c %g "$dev")"
    break
  fi
done

# Drop to node (uid 1000) with every capability gone, as with cap_drop: ALL.
export HOME=/home/node USER=node LOGNAME=node
exec setpriv --reuid=1000 --regid=1000 $groups --inh-caps=-all --bounding-set=-all --no-new-privs \
  /opt/bot/entrypoint.sh
