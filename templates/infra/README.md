# templates/infra: reference infrastructure samples

Copyable samples for [docs/20: Reference infrastructure](../../docs/20-reference-infrastructure.md). They describe one Proxmox VE server with LXC containers: a Claude CT, a Hermes ops-agent CT, an OpenBao secrets CT, GitLab CE with a separate runner, monitoring, an egress proxy and a VPN edge.

**These are samples, not an installer.** Every value is an example. Addresses come from RFC 1918 and RFC 5737 ranges (`10.10.0.0/24`, `10.10.20.0/24`, `203.0.113.10`). Secrets appear only as `<PLACEHOLDER>`s. Read each file, change it to fit your setup, and run it step by step in the build order from docs/20 section 13.

| File | What it is | Runs on |
|---|---|---|
| [`pct-create.sh`](./pct-create.sh) | The CT layout as `pct create` commands (IDs, bridges, resources, unprivileged, feature flags) | Proxmox host |
| [`proxmox-hermes-token.sh`](./proxmox-hermes-token.sh) | Scoped Proxmox role, user and API token for Hermes, plus a read-only monitoring token | Proxmox host |
| [`firewall/cluster.fw`](./firewall/cluster.fw) | Datacenter firewall: aliases, the one public port, API access | `/etc/pve/firewall/` |
| [`firewall/200.fw`](./firewall/200.fw) | Claude CT firewall: default deny in and out, named flows only | `/etc/pve/firewall/` |
| [`firewall/110.fw`](./firewall/110.fw) | OpenBao CT firewall | `/etc/pve/firewall/` |
| [`firewall/nat.nft`](./firewall/nat.nft) | nftables NAT for a single public address: the egress proxy and VPN edge only | Proxmox host |
| [`openbao/approle-setup.sh`](./openbao/approle-setup.sh) | Audit device, KV and SSH CA engines, policies, AppRoles, wrapped secret_id delivery, JWT auth for GitLab CI | admin shell |
| [`openbao/policies/`](./openbao/policies/claude-ct.hcl) | One policy per CT: `claude-ct`, `hermes-ct`, `monitor-ct`, `gitlab-ci` | OpenBao |
| [`openbao/agent-claude.hcl`](./openbao/agent-claude.hcl) | Bao Agent for the Claude CT: AppRole auto-auth, secrets rendered to tmpfs | Claude CT |
| [`hermes/config.yaml`](./hermes/config.yaml) | Hermes Agent config sketch: approvals, approvers, deny rules, local backend | Hermes CT |
| [`gitlab-runner.md`](./gitlab-runner.md) | GitLab Runner CT notes: isolation, registration, proxy, secrets via JWT | runner CT |
| [`backup/backup-jobs.sh`](./backup/backup-jobs.sh) | PBS storage, nightly backup job with retention, app-consistent dumps | Proxmox host |
| [`backup/restore-test.sh`](./backup/restore-test.sh) | Monthly restore test to a new ID on an isolated bridge | Proxmox host |

## About accuracy

- Proxmox, OpenBao and GitLab commands follow those projects' documentation. Check the flags against the version you run (`pct help create`, `bao <cmd> -h`, `gitlab-runner register --help`).
- The Hermes file uses the key names from Hermes Agent's own docs (`cli-config.yaml.example` and the Security page, <https://github.com/NousResearch/hermes-agent>). Hermes changes quickly, so compare it with the example config of the release you install.
- HashiCorp Vault users: every OpenBao command has a `vault` equivalent with the same paths.

## Never commit real values

Keep your filled-in copies out of public repos. Secret values go into OpenBao by hand (`bao kv put ... key=-` reads from stdin), never into these files, a shell history, a chat or a ticket.
