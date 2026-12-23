#!/usr/bin/env bash
# Scoped Proxmox VE API token for the Hermes ops agent (docs/20 section 6). SAMPLE.
# Run on the Proxmox host as root.
#
# The role can READ, power-manage, snapshot and back up guests. It cannot create,
# destroy or reconfigure guests, roll back snapshots, allocate storage, or change
# users and permissions. Those stay with a human account.
set -euo pipefail

ROLE="HermesOps"
USER_ID="hermes@pve"
TOKEN_ID="ops"

pveum role add "$ROLE" -privs "VM.Audit,VM.PowerMgmt,VM.Snapshot,VM.Backup,Datastore.Audit,Sys.Audit"

# A pve-realm user with no password set: it cannot log in to the web UI.
pveum user add "$USER_ID" --comment "Hermes ops agent (API token only)"

# Privilege separation on: the token's effective rights = user ACLs AND token ACLs.
# The secret is printed ONCE. Store it in OpenBao (kv/hermes/proxmox) and nowhere else.
pveum user token add "$USER_ID" "$TOKEN_ID" --privsep 1 --comment "Hermes ops"

for target in "--users $USER_ID" "--tokens $USER_ID!$TOKEN_ID"; do
  # shellcheck disable=SC2086
  pveum acl modify /vms $target --roles "$ROLE"
  # shellcheck disable=SC2086
  pveum acl modify /storage $target --roles PVEDatastoreUser
  # shellcheck disable=SC2086
  pveum acl modify /nodes $target --roles PVEAuditor
done

# Read-only token for monitoring (prometheus-pve-exporter), same pattern:
#   pveum user add monitor@pve
#   pveum user token add monitor@pve exporter --privsep 1
#   pveum acl modify / --users monitor@pve --roles PVEAuditor
#   pveum acl modify / --tokens 'monitor@pve!exporter' --roles PVEAuditor
#
# API calls then carry:
#   Authorization: PVEAPIToken=hermes@pve!ops=<TOKEN_SECRET>
