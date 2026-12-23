#!/usr/bin/env bash
# Monthly restore test (docs/20 section 9). SAMPLE. Run on the Proxmox host.
# Restores the LATEST backup of one CT to a NEW ID on an isolated bridge, boots it,
# runs a health check, records the result, and removes the test copy.
# Hermes may run it after an approval card; the source CT is never touched.
#
# Usage: restore-test.sh <SOURCE_CT_ID> <TEST_CT_ID> <HEALTH_CMD>
#   e.g. restore-test.sh 210 9210 "gitlab-rake gitlab:check SANITIZE=true"
set -euo pipefail

SRC="$1"; TEST="$2"; HEALTH="$3"
STORAGE_BACKUP="pbs-main"
STORAGE_GUEST="<STORAGE>"
ISOLATED_BRIDGE="vmbr9"   # a bridge with no uplink and no route to other zones
LOG="/var/log/restore-tests.log"

if pct status "$TEST" >/dev/null 2>&1; then
  echo "test ID $TEST already exists; refusing to overwrite" >&2
  exit 2
fi

latest=$(pvesm list "$STORAGE_BACKUP" --vmid "$SRC" | awk 'NR>1 {print $1}' | sort | tail -n 1)
[ -n "$latest" ] || { echo "no backup found for CT $SRC" >&2; exit 3; }

pct restore "$TEST" "$latest" --storage "$STORAGE_GUEST" --unique 1
pct set "$TEST" --onboot 0 --net0 name=eth0,bridge="$ISOLATED_BRIDGE",ip=10.10.250.10/24
pct start "$TEST"
sleep 30

if pct exec "$TEST" -- sh -c "$HEALTH" >/dev/null 2>&1; then result=PASS; else result=FAIL; fi
echo "$(date -Is) restore-test src=$SRC test=$TEST archive=$latest result=$result" | tee -a "$LOG"

pct stop "$TEST"
pct destroy "$TEST" --purge 1   # destroys the TEST copy only (ID checked unused above)
[ "$result" = PASS ]
