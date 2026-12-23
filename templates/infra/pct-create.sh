#!/usr/bin/env bash
# CT layout for the reference infrastructure (docs/20-reference-infrastructure.md).
# Run on the Proxmox VE host as root. Review every value first: this is a SAMPLE.
#
# Placeholders (replace before running):
#   <TEMPLATE>      a CT template from `pveam available` / `pveam download`,
#                   e.g. local:vztmpl/debian-12-standard_<VERSION>_amd64.tar.zst
#   <STORAGE>       guest storage id, e.g. local-zfs or local-lvm
#   <SSH_PUBKEY>    path to the operator's public key file
#
# Addresses are RFC 1918 examples: mgmt 10.10.0.0/24 on vmbr1, dev 10.10.20.0/24 on vmbr2.
# edge and egress get their own vmbr0 leg when the uplink hands out addresses. With ONE
# public address, drop those legs and use firewall/nat.nft on the host instead.
# Every CT is unprivileged and starts with its firewall flag on (firewall=1 on net0);
# the per-CT rules live in /etc/pve/firewall/<ID>.fw (see firewall/).
set -euo pipefail

TEMPLATE="<TEMPLATE>"
STORAGE="<STORAGE>"
SSH_PUBKEY="<SSH_PUBKEY>"
MGMT_GW="10.10.0.1"
DEV_GW="10.10.20.1"

common=(--unprivileged 1 --onboot 1 --ostype debian --ssh-public-keys "$SSH_PUBKEY" --swap 512)

# 100 edge: VPN endpoint (WireGuard or Tailscale). Needs /dev/net/tun passed through.
pct create 100 "$TEMPLATE" --hostname edge "${common[@]}" \
  --cores 1 --memory 512 --rootfs "$STORAGE":4 \
  --net0 name=eth0,bridge=vmbr0,ip=dhcp,firewall=1 \
  --net1 name=eth1,bridge=vmbr1,ip=10.10.0.5/24,firewall=1 \
  --dev0 /dev/net/tun

# 110 openbao: secrets. Data on its own mount point so it can be sized and backed up on its own.
pct create 110 "$TEMPLATE" --hostname openbao "${common[@]}" \
  --cores 2 --memory 2048 --rootfs "$STORAGE":8 \
  --mp0 "$STORAGE":8,mp=/var/lib/openbao \
  --net0 name=eth0,bridge=vmbr1,ip=10.10.0.10/24,gw="$MGMT_GW",firewall=1

# 120 hermes: ops agent.
pct create 120 "$TEMPLATE" --hostname hermes "${common[@]}" \
  --cores 2 --memory 4096 --rootfs "$STORAGE":32 \
  --net0 name=eth0,bridge=vmbr1,ip=10.10.0.20/24,gw="$MGMT_GW",firewall=1

# 130 monitor: Prometheus, Alertmanager, Loki, Grafana.
pct create 130 "$TEMPLATE" --hostname monitor "${common[@]}" \
  --cores 2 --memory 4096 --rootfs "$STORAGE":100 \
  --net0 name=eth0,bridge=vmbr1,ip=10.10.0.30/24,gw="$MGMT_GW",firewall=1

# 140 egress: forward proxy with a domain allowlist; the only dev CT with a WAN leg.
pct create 140 "$TEMPLATE" --hostname egress "${common[@]}" \
  --cores 1 --memory 512 --rootfs "$STORAGE":8 \
  --net0 name=eth0,bridge=vmbr2,ip=10.10.20.5/24,firewall=1 \
  --net1 name=eth1,bridge=vmbr0,ip=dhcp,firewall=1

# 200 claude: Claude Code + Zaude. Add --features nesting=1 only if you run containers inside it.
pct create 200 "$TEMPLATE" --hostname claude "${common[@]}" \
  --cores 8 --memory 16384 --rootfs "$STORAGE":200 \
  --net0 name=eth0,bridge=vmbr2,ip=10.10.20.10/24,gw="$DEV_GW",firewall=1

# 210 gitlab: GitLab CE (Omnibus).
pct create 210 "$TEMPLATE" --hostname gitlab "${common[@]}" \
  --cores 4 --memory 8192 --rootfs "$STORAGE":200 \
  --net0 name=eth0,bridge=vmbr2,ip=10.10.20.20/24,gw="$DEV_GW",firewall=1

# 220 runner: GitLab Runner with the Docker executor (nesting + keyctl for Docker in an unprivileged CT).
# Dream tier: use a VM (qm create) instead; CI runs untrusted code.
pct create 220 "$TEMPLATE" --hostname runner "${common[@]}" \
  --cores 4 --memory 8192 --rootfs "$STORAGE":100 \
  --features nesting=1,keyctl=1 \
  --net0 name=eth0,bridge=vmbr2,ip=10.10.20.30/24,gw="$DEV_GW",firewall=1

echo "Created. Next: firewall files, then start CTs in build order (docs/20 section 13)."
