#!/usr/bin/env bash
# Backup schedule for the reference infrastructure (docs/20 section 9). SAMPLE.
# Run on the Proxmox host as root. Replace every <PLACEHOLDER>.
set -euo pipefail

# 1. Add Proxmox Backup Server as storage (PBS on a separate machine or separate disks).
#    --encryption-key autogen creates a client-side key; keep an OFFLINE copy of it
#    (lost key = lost backups). The password is read from a prompt or a file, never inline.
pvesm add pbs pbs-main \
  --server 10.10.0.40 --datastore <DATASTORE> \
  --username <PBS_USER>@pbs --fingerprint <PBS_FINGERPRINT> \
  --encryption-key autogen
#    Minimum tier without PBS: a directory storage on another disk or a NAS mount, e.g.
#    pvesm add dir backup-disk --path /mnt/backup --content backup

# 2. Nightly backup of every guest, snapshot mode, with retention.
#    Schedules use systemd calendar-event syntax.
pvesh create /cluster/backup \
  --id nightly-all --schedule "*-*-* 02:30" \
  --storage pbs-main --all 1 --mode snapshot \
  --prune-backups "keep-daily=7,keep-weekly=4,keep-monthly=6" \
  --notes-template "{{guestname}}" \
  --notification-mode notification-system

# 3. App-consistent dumps BEFORE the CT backup runs (inside the CTs, via cron or systemd timers):
#    CT 110 (OpenBao), hourly:
#      bao operator raft snapshot save /var/lib/openbao/snapshots/raft-$(date +%Y%m%d%H).snap
#      (keep the newest 48; the directory is inside the CT backup)
#    CT 210 (GitLab), nightly 01:30:
#      gitlab-backup create CRON=1
#      plus copy /etc/gitlab/gitlab-secrets.json and /etc/gitlab/gitlab.rb to a
#      root-only directory inside the CT backup: gitlab-backup does NOT include them.

# 4. Host config, nightly: /etc/pve is a database-backed filesystem, so copy it out.
#    tar czf /root/host-config-$(date +%F).tgz /etc/pve /etc/network/interfaces /etc/nftables.conf
#    and ship the archive to backup storage (e.g. proxmox-backup-client backup host.pxar:/root/host-config).

# 5. On the PBS side (PBS web UI or proxmox-backup-manager): a verify job (weekly),
#    prune and garbage collection (daily), and a sync job to an off-site PBS (daily).
