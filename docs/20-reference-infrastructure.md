# 20 — Reference infrastructure: a self-hosted home for Claude Code development

One Proxmox VE server, split into LXC containers (CTs). Claude Code sessions run in their own CT. An ops agent (Hermes Agent) runs the server day to day. Secrets live in OpenBao on the same server and reach each CT as short-lived, scoped credentials. A self-hosted GitLab CE holds the code that must never go to GitHub.

This is one coherent reference design, not a list of tips. Every component is described from its own official documentation. Sizes, addresses and names are examples. Swap them for yours. Copyable samples are in [`templates/infra/`](../templates/infra/README.md).

> **Two different "vaults".** In this chapter, **OpenBao** is the secrets store. The **Zaude vault** ([docs/04](./04-vault.md)) is your notes repository. They are unrelated. The Zaude vault can live in the GitLab CT like any other repo.

---

## Contents

1. [Goals and threat model](#1-goals-and-threat-model)
2. [Architecture](#2-architecture)
3. [CT inventory](#3-ct-inventory)
4. [Network design](#4-network-design)
5. [The Claude CT](#5-the-claude-ct)
6. [The Hermes ops-agent CT](#6-the-hermes-ops-agent-ct)
7. [The secrets CT (OpenBao)](#7-the-secrets-ct-openbao)
8. [The GitLab CTs](#8-the-gitlab-cts)
9. [Backups](#9-backups)
10. [Monitoring](#10-monitoring)
11. [Updates and patching](#11-updates-and-patching)
12. [Sizing tiers](#12-sizing-tiers)
13. [Day-1 build order](#13-day-1-build-order)
14. [How it maps to the Zaude workflow](#14-how-it-maps-to-the-zaude-workflow)

---

## 1. Goals and threat model

### Goals

| Goal | How the design meets it |
|---|---|
| Claude works fast, with real tools, unattended for hours | A dedicated CT with full Bash, its own git remotes and an allowlisted path to the internet |
| A mistake by an agent cannot take out the server | Each agent holds only the privileges its job needs. The fence is on the server side: Proxmox roles, OpenBao policies, GitLab protected branches. A prompt cannot widen those. |
| No long-lived secret on disk in an agent CT | OpenBao issues tokens with short TTLs; Bao Agent renders them to `tmpfs`; every read is audited |
| Private code stays private | GitLab CE in its own CT; mirroring to GitHub is an explicit per-project decision by an admin |
| Everything can be rebuilt | Nightly backups to separate storage, plus a restore test on a schedule |
| A human approves destructive actions | Hermes approval cards and Zaude's announce-and-pause rule ([docs/11](./11-best-practices.md#on-destructive-actions)) are the same idea, used at two layers |

### Threat model

It uses the same frame as [docs/18](./18-threat-model.md): agents are **partially trusted**. They do useful work, but they are not trusted to be correct or free of prompt injection.

| Threat | Defended by | Residual risk |
|---|---|---|
| Claude runs a destructive command by mistake | The Claude CT is unprivileged and holds no Proxmox credential; Zaude hooks; nightly backups | Anything inside the Claude CT itself (worktrees, caches) can be lost until the last backup |
| Prompt injection makes Claude exfiltrate code or secrets | An egress allowlist through a proxy CT; OpenBao tokens that are scoped and short-lived; an audit log | Data can still leave through an allowed destination, such as a model API. Keep the allowlist short. |
| Hermes runs a destructive infra action by mistake | The Proxmox API token has no destroy or allocate privileges; approval cards fail closed on timeout | Actions inside its granted role (stop, snapshot) still run. That is why the role is small. |
| A stolen CT credential | TTLs measured in minutes or hours; CIDR-bound AppRole; one policy per CT | A token is usable until it expires. The audit log shows every use. |
| The host is compromised (root on Proxmox) | **Not defended.** Root on the host owns every CT, the OpenBao memory and the backups. | Keep the host minimal. Reach it only over the VPN, with 2FA on the web UI. |
| Disk failure or a bad upgrade | A ZFS mirror; Proxmox Backup Server on separate storage; a snapshot before every upgrade | A restore takes time. Test it (§9). |
| Code reaches GitHub by accident | Mirroring is admin-only; private groups have no mirror; there is no GitHub credential in the Claude CT for private repos | A human with admin rights can still add a mirror |

**Why LXC containers, not VMs, for most roles.** CTs share the host kernel. They start in seconds and cost little memory. An unprivileged CT maps root inside the CT to a non-root user on the host (Proxmox `pct` docs). That boundary is good enough for partially trusted agents. It is weaker than a VM. The one place where hostile code runs on purpose is the CI runner (it builds arbitrary branches), so that role becomes a VM at the dream tier (§8).

---

## 2. Architecture

```mermaid
flowchart LR
  operator["Operator laptop"] -->|"WireGuard or Tailscale"| edge
  chat["Chat app: Telegram, Slack or Matrix"] <-->|"approval cards"| hermes
  subgraph host["Proxmox VE host"]
    subgraph mgmt["vmbr1 management 10.10.0.0/24"]
      edge["CT 100 edge VPN"]
      bao["CT 110 OpenBao"]
      hermes["CT 120 Hermes ops agent"]
      mon["CT 130 monitoring"]
      pveapi["Proxmox API 8006"]
    end
    subgraph dev["vmbr2 dev 10.10.20.0/24"]
      proxy["CT 140 egress proxy"]
      claude["CT 200 Claude Code"]
      gitlab["CT 210 GitLab CE"]
      runner["CT 220 GitLab runner"]
    end
  end
  pbs[("Proxmox Backup Server on separate storage")]
  internet(("Internet allowlist"))
  hermes -->|"scoped API token"| pveapi
  hermes -->|"SSH with signed certs"| claude
  claude -->|"AppRole, short TTL"| bao
  hermes -->|"AppRole, short TTL"| bao
  runner -->|"JWT from GitLab CI"| bao
  claude -->|"git over HTTPS"| gitlab
  runner --> gitlab
  claude --> proxy
  gitlab --> proxy
  hermes --> proxy
  proxy --> internet
  mon -->|"scrape"| claude
  mon -->|"scrape"| gitlab
  mon -->|"alerts"| hermes
  host -->|"nightly backup"| pbs
```

How to read it. The management bridge holds the control plane: the Proxmox API, secrets, the ops agent and monitoring. The dev bridge holds the work: Claude, GitLab and the CI runner. Nothing on the dev bridge can reach the Proxmox API. Every CT reaches the internet only through the proxy, and only to named domains.

---

## 3. CT inventory

Resources are the **recommended** tier (§12). IDs and addresses are examples from RFC 1918 ranges.

| ID | Name | Purpose | vCPU / RAM / disk | Privileged? | Network zone | Notes |
|---|---|---|---|---|---|---|
| 100 | `edge` | WireGuard or Tailscale endpoint; the only way in | 1 / 512 MB / 4 GB | Unprivileged | WAN + mgmt `10.10.0.5` | Needs `/dev/net/tun` passed through (`--dev0`) |
| 110 | `openbao` | Secrets store, PKI, SSH CA, audit log | 2 / 2 GB / 16 GB | Unprivileged | mgmt `10.10.0.10` | Integrated (raft) storage on its own disk |
| 120 | `hermes` | Ops agent: watches, reports, operates the server | 2 / 4 GB / 32 GB | Unprivileged | mgmt `10.10.0.20` | Holds the scoped Proxmox API token |
| 130 | `monitor` | Prometheus, Alertmanager, Loki, Grafana | 2 / 4 GB / 100 GB | Unprivileged | mgmt `10.10.0.30` | Read-only `PVEAuditor` token |
| 140 | `egress` | Forward proxy with a domain allowlist | 1 / 512 MB / 8 GB | Unprivileged | dev `10.10.20.5` + WAN | The only dev CT with a route out |
| 200 | `claude` | Claude Code sessions, Zaude, worktrees, review-seat CLIs | 8 / 16 GB / 200 GB | Unprivileged | dev `10.10.20.10` | `nesting=1` only if you run containers inside it |
| 210 | `gitlab` | GitLab CE (Omnibus) | 4 / 8 GB / 200 GB | Unprivileged | dev `10.10.20.20` | Backups plus `gitlab-secrets.json` (§9) |
| 220 | `runner` | GitLab Runner, Docker executor | 4 / 8 GB / 100 GB | Unprivileged | dev `10.10.20.30` | `nesting=1,keyctl=1` for Docker. A VM at the dream tier. |
| — | `pbs` | Proxmox Backup Server | 2 / 4 GB / separate disks | — | mgmt `10.10.0.40` | A separate machine, or at least separate disks (§9) |

**Why everything is unprivileged.** A privileged CT runs container root as host root. Proxmox's documentation treats unprivileged CTs as the safe default. None of these roles needs host root. The two exceptions to "plain" CTs are feature flags (`tun` for the VPN, `nesting`/`keyctl` for Docker), not privilege.

Optional at the dream tier: `201 claude-2` for a second parallel builder, a separate `review` CT for the external review-seat CLIs, and a staging CT for previews.

---

## 4. Network design

### Bridges and zones

| Bridge | Subnet (example) | Who is on it | Routed to |
|---|---|---|---|
| `vmbr0` | public uplink, e.g. `203.0.113.10/24` | host uplink, `edge` WAN leg, `egress` WAN leg | the internet |
| `vmbr1` | `10.10.0.0/24` management | host (`10.10.0.2`, web UI and API on `8006`), `edge`, `openbao`, `hermes`, `monitor`, `pbs` | dev, only for the named flows below |
| `vmbr2` | `10.10.20.0/24` dev | `egress`, `claude`, `gitlab`, `runner` | management, only on `8200` (OpenBao) and to the monitor |
| VPN | `10.10.99.0/24` | operator devices | management and dev, on the ports named below |

The host routes between the bridges. The **Proxmox firewall** decides what may cross: it is enabled at datacenter, host and per-CT level, with `policy_in: DROP` and `policy_out: DROP` on every CT. The host also masquerades (NAT) only for `egress` and `edge`. (Proxmox SDN with VNets is an alternative way to define the same zones. Use whichever you already know.)

**Why two inner bridges.** The question "can this CT reach the Proxmox API?" should be answered by topology, not by a rule that someone might later loosen. Nothing on `vmbr2` has a route to `10.10.0.2:8006`.

### Allowed flows (everything else is dropped)

| From | To | Port | Why |
|---|---|---|---|
| VPN `10.10.99.0/24` | host | 8006, 22 | operator UI and shell |
| VPN | `claude` | 22 | attach to tmux sessions |
| VPN | `gitlab` | 443, 22 | web UI and git |
| VPN | `monitor` | 3000 | Grafana |
| `claude`, `runner`, `hermes` | `openbao` | 8200 | secrets |
| `hermes`, `monitor` | host | 8006 | Proxmox API (scoped tokens) |
| `hermes` | all CTs | 22 | patching via SSH with signed certificates |
| `claude`, `runner` | `gitlab` | 443, 22 | git |
| `hermes` | `gitlab` | 443 | read-only API for the weekly mirror report (§8) |
| `monitor` | `hermes` | its webhook port | alerts from Alertmanager |
| `monitor` | all CTs | 9100 and app metrics ports | scrape |
| all CTs | `monitor` | 3100 | logs to Loki |
| dev CTs, `hermes` | `egress` | 3128 | the only route out |
| all CTs | `pbs` | — | none needed: the host pushes backups |

### Public ports

Only **one**: the VPN. For WireGuard, that is UDP `51820` on `edge`. For Tailscale, it is none, because Tailscale connects out to its coordination server. The Proxmox web UI, GitLab, Grafana and OpenBao are never exposed to the internet. If you need a public GitLab later, put a reverse proxy in its own CT and name that port here. Do not open `210` directly.

### Egress allowlist

The `egress` CT runs a forward proxy such as Squid with a domain allowlist. Claude Code reads the standard `HTTPS_PROXY` variable. The allowlist has these entries:

- the model APIs you use (for Claude Code, the endpoints in Anthropic's network-configuration docs, chiefly `api.anthropic.com`);
- package registries (Debian mirrors, npm, PyPI, crates, and so on);
- `github.com` only if public repos are part of the work (§8);
- the endpoints of your external review seats ([docs/19](./19-field-workflow.md));
- the chat platform Hermes uses.

Set `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1` in the Claude CT to drop the optional telemetry and error-reporting endpoints from the list.

### Remote access: WireGuard or Tailscale

| | WireGuard | Tailscale |
|---|---|---|
| Public port | UDP 51820 | none |
| Identity | static key pairs you manage | SSO identity, device approval, ACLs in its admin console |
| Third party in the path | none | the coordination server (traffic stays peer-to-peer where possible) |
| Best when | you want zero external dependency | you want SSO, MFA and device posture with no port open |

Both are good choices. The design is the same either way: the VPN lands on `edge`, and the firewall admits `10.10.99.0/24` to the listed ports only.

---

## 5. The Claude CT

**What runs there.** Claude Code; Zaude (the kernel plus the optional workflow layer, [docs/02](./02-installation.md)); the field-workflow hooks and loop tools ([docs/19](./19-field-workflow.md)); `git` worktrees; the CLIs of your external review seats; `tmux` so sessions survive a dropped VPN connection. A non-root `claude` user owns all of it.

**Why its own CT.** Claude runs with broad Bash. [docs/18](./18-threat-model.md) is honest that same-user Bash can bypass tool-level gates. So the strongest fence is what the CT can **reach** and what credentials it **holds**, not what the hooks forbid.

### How it reads secrets

1. **Bao Agent** (`bao agent`) runs in the CT as its own system user. It logs in with **AppRole**: the `role_id` is a file installed at build time; the `secret_id` is delivered **response-wrapped** (single use, 120 s wrap TTL) by the operator or by Hermes, and the agent deletes the file after reading it.
2. The agent holds the OpenBao token and renews it. TTL 1 h, max 8 h, bound to the CT's IP with `token_bound_cidrs`.
3. Templates render only what the session needs into `/run/secrets` (a `tmpfs`, mode `0400`):
   - the model API key, read by Claude Code through its `apiKeyHelper` setting (a script that prints the key). It is never placed in `settings.json`.
   - a GitLab project access token for `git` over HTTPS, via a credential helper.
4. Policy `claude-ct` ([sample](../templates/infra/openbao/policies/claude-ct.hcl)) allows **read** on `kv/data/claude/*` and nothing else: no `sys/`, no other CT's paths, no policy writes.

What this does **not** do: a key the session can use is a key the session can read. If you use an API key, it is a static KV secret. The defense is scope (a dedicated key in its own workspace with a spend limit), rotation, and the OpenBao audit log that shows every read. If you sign in with a subscription account instead, Claude Code stores its own credential under the user's home directory, and OpenBao does not manage it.

### May reach / may not reach

| May reach | May not reach |
|---|---|
| `gitlab` (443/22) | the Proxmox API or host (no route; on another bridge) |
| `openbao:8200` (its own paths only, enforced by policy) | `hermes`, `monitor`, `pbs` |
| `egress:3128` (allowlisted domains only) | the internet directly |
| `monitor:3100` (log push) | other CTs' SSH |

### Zaude configuration in this CT

- `no-offlimits-host.py`: list the management subnet and the host address as off-limits. Topology already blocks them; the hook turns an attempt into a loud refusal in the session instead of a silent timeout.
- `expensive-run-needs-ok.py` and `noisy-output-must-be-filtered.py`: set them up as [docs/06](./06-hooks.md) describes.
- The audit gate (`audit-gate.py`) guards pushes to your protected branches. GitLab's protected branches are the server-side fence behind it (§8).

---

## 6. The Hermes ops-agent CT

### Which "Hermes"

**Hermes Agent** by Nous Research (open source, MIT: <https://github.com/NousResearch/hermes-agent>). It is a long-running agent with a CLI and a messaging gateway (Telegram, Discord, Slack, WhatsApp, Signal, Email and more), a built-in cron scheduler, persistent memory, skills, MCP client support, and pluggable terminal backends (`local`, `docker`, `ssh`, `modal`, `daytona`, `vercel_sandbox`). Configuration is `~/.hermes/config.yaml`; secrets such as bot tokens and API keys go in `~/.hermes/.env`. Everything below uses only features its docs describe.

### What it manages

| Job | How | Privilege used |
|---|---|---|
| Daily health report | Hermes cron job; delivers to the ops chat | read-only API token |
| Alert triage | Alertmanager posts to Hermes; Hermes reads metrics and logs, explains, proposes a fix | read-only |
| Backup watch | checks the last backup task status per guest and the last restore-test record (§9) | `Datastore.Audit`, `VM.Audit` |
| Snapshot before change | creates a CT snapshot before any patch or config change | `VM.Snapshot` |
| Start, stop, reboot a CT | after an approval card | `VM.PowerMgmt` |
| Patching CTs | SSH into each CT as `ops` with an OpenBao-signed certificate (TTL 30 min); runs the package manager | SSH cert principal `ops` |
| Secret delivery | issues **wrapped** AppRole `secret_id`s for other CTs' roles (the "trusted orchestrator" pattern) | its policy allows `secret-id` creation only for named roles |

Never granted: destroying or creating guests (`VM.Allocate`), changing guest hardware or config (`VM.Config.*`), rolling back snapshots (`VM.Snapshot.Rollback`), storage allocation beyond backup space, user or permission changes (`Permissions.Modify`, `User.Modify`), host system changes (`Sys.Modify`). Those stay with a human using a separate account. This split is the server fact that makes the agent safe. The Proxmox API refuses those calls no matter what the model decides.

### Proxmox API permissions

Proxmox API tokens belong to a user. With **privilege separation** on (`--privsep 1`), a token's effective permissions are the intersection of the user's and the token's own ACLs. The sample [`proxmox-hermes-token.sh`](../templates/infra/proxmox-hermes-token.sh) does the following:

- it creates a custom role `HermesOps` with `VM.Audit, VM.PowerMgmt, VM.Snapshot, VM.Backup, Datastore.Audit, Sys.Audit`;
- it creates the user `hermes@pve`, with no password login, and a token `hermes@pve!ops` with privilege separation;
- it grants the role on `/vms`, `PVEDatastoreUser` on `/storage` (needed to write backups) and `PVEAuditor` on `/nodes`, for both the user and the token.

Calls carry the header `Authorization: PVEAPIToken=hermes@pve!ops=<TOKEN_SECRET>`. The token secret lives in OpenBao (`kv/hermes/proxmox`), not in a file.

### How a human approves destructive actions

Hermes has its own approval layer (Hermes security docs):

- `approvals.mode: manual`. Flagged commands always wait for a human. (`smart` lets an auxiliary model approve low-risk ones; `off` disables the prompts.)
- On a messaging platform, the approval arrives as a **card** with Allow Once, Allow Session, Always and Deny. `approvals.approvers` narrows who may answer. `approvals.approvers_only: true` makes even the requester unable to self-approve.
- `approvals.timeout` (default 300 s). **No answer means deny** (fail-closed).
- `cron_mode: deny`, `single_query_mode: deny` and `unattended_mode: deny`. A scheduled or unattended run that hits a flagged command is blocked, not auto-approved.
- `approvals.deny`: glob patterns blocked even under `--yolo`. `approvals.tools`: a per-tool `allow` / `ask` / `deny` level, decided from config, never by a model.
- A hardline blocklist ships in the code below all of that.
- With `terminal.backend: local` inside its own CT, the dangerous-command checks are **active**. (Hermes skips them only for the container backends, where the container is the boundary.)
- The messaging gateway denies every user who is not on an allowlist, such as `TELEGRAM_ALLOWED_USERS`, or paired by DM.

Hermes's own `SECURITY.md` says the approval gate is a **heuristic** that catches cooperative-mode mistakes, not a containment boundary. That is why this design puts the boundary in the Proxmox role and the CT, and uses the approval card as the human check on top.

**The tie to Zaude's announce-and-pause rule.** [docs/11](./11-best-practices.md#on-destructive-actions) makes Claude announce a destructive action (Action / Risk / Rollback) and pause one beat before acting. The Hermes card is the same contract at the infrastructure layer, and stricter: it **waits** for a named approver and denies on timeout. Ask Hermes, in its system prompt or a skill, to put the same three lines in every card it raises:

```
Action:   stop CT 210 (gitlab) for the 02:00 patch window
Risk:     GitLab unavailable for about 5 minutes
Rollback: snapshot pre-patch-<date> taken; pct rollback by a human if needed
```

A sketch of the config is in [`templates/infra/hermes/config.yaml`](../templates/infra/hermes/config.yaml). It follows the real key names in Hermes's docs. Values are placeholders.

---

## 7. The secrets CT (OpenBao)

**Why OpenBao.** It is an open-source (MPL-2.0) fork of HashiCorp Vault, run under the Linux Foundation. It has the same API and concepts and uses the `bao` CLI. HashiCorp Vault works the same way with `vault` in place of `bao`. Pick either. The design does not change.

**Storage.** Integrated storage (raft) on the CT's own disk. One node is fine on one server. Raft snapshots (`bao operator raft snapshot save`) are the backup unit (§9).

### Unseal options

OpenBao starts **sealed** after every restart. Something must provide the root key before it serves secrets.

| Option | How | Trade-off |
|---|---|---|
| Shamir (default) | a human enters 3 of 5 key shares after a restart | the strongest separation, but secrets are down until a human acts, so agents stall after a reboot at 03:00 |
| Transit auto-unseal | a second, small OpenBao (another host, or a hardened CT on a different machine) holds the unseal key | unattended restarts; that second instance is now critical, and must not live only on this host |
| Cloud KMS auto-unseal | AWS KMS, GCP Cloud KMS, Azure Key Vault or OCI KMS holds the key | unattended; adds a cloud dependency and an outbound flow from `openbao` |
| PKCS#11 / HSM | a hardware module holds the key | strongest unattended option; needs hardware and a release that supports it |
| Static key | OpenBao's `static` seal reads a key from config | unattended and simple; only as strong as where that key lives (never on the same disk as the data) |

Recommended: Shamir for the minimum tier, transit or KMS for recommended and dream, with recovery keys printed and stored offline. Whichever you choose, it must not leave the unseal key on the same disk as the data it protects. That would make the seal decorative.

### Auth methods and policies

| CT | Auth method | Policy (sample) | Token TTL / max | Can do |
|---|---|---|---|---|
| `claude` | AppRole `claude-ct`, CIDR-bound | [`claude-ct.hcl`](../templates/infra/openbao/policies/claude-ct.hcl) | 1 h / 8 h | read `kv/claude/*` |
| `hermes` | AppRole `hermes-ct`, CIDR-bound | [`hermes-ct.hcl`](../templates/infra/openbao/policies/hermes-ct.hcl) | 30 min / 4 h | read `kv/hermes/*`; sign SSH certs for `ops`; issue wrapped secret_ids for named roles |
| `runner` (CI jobs) | JWT from GitLab CI `id_tokens`, bound to project path and protected refs | [`gitlab-ci.hcl`](../templates/infra/openbao/policies/gitlab-ci.hcl) | 10 min / 20 min | read `kv/ci/<project>/*` |
| `monitor` | AppRole `monitor-ct` | [`monitor-ct.hcl`](../templates/infra/openbao/policies/monitor-ct.hcl) | 1 h / 24 h | read `kv/monitor/*` (the `PVEAuditor` token) |
| humans | OIDC (GitLab as the provider) or userpass with TOTP MFA | `admin` (break-glass) | 1 h | everything; every use is audited |

**Why AppRole for CTs and JWT for CI.** A CT is a long-lived machine, so AppRole with a CIDR-bound, single-use `secret_id` fits. A CI job is short-lived and GitLab already signs an identity token for it. The JWT method verifies that token against GitLab's JWKS and binds it to `project_path` and `ref_protected`, so a job on an unprotected branch gets nothing. No CI variable holds a secret.

### Audit log

Enable a **file audit device** first, before any secret is written. Ship the file to Loki (§10). The log records every request and response, with secret values HMAC'd, not in plain text. OpenBao refuses to create audit devices through the API by default (`unsafe_allow_api_audit_creation = false`), so declare the device in the server config file. An agent token can then never turn auditing off.

The setup snippet is [`templates/infra/openbao/approle-setup.sh`](../templates/infra/openbao/approle-setup.sh). The agent config for the Claude CT is [`templates/infra/openbao/agent-claude.hcl`](../templates/infra/openbao/agent-claude.hcl).

---

## 8. The GitLab CTs

**Why self-hosted GitLab CE.** Some code must never leave the building: customer-specific work, security tooling, anything under an NDA. GitLab CE (the free, MIT-licensed edition) gives you repos, merge requests, CI/CD, protected branches, push mirroring and an OIDC provider in one Omnibus package.

### Protected branches (the server fact behind the audit gate)

- `main` and `release/*` are set to **Allowed to push: No one** and **Allowed to merge: Maintainers**, with force push off.
- Claude's project access token has the **Developer** role and pushes to `ai/*` branches only. GitLab refuses its push to `main` whatever the session decides.
- Protected tags `v*` mean only Maintainers can create release tags.
- Merge requests need a green pipeline (the "Pipelines must succeed" setting). Approval rules that **block** a merge are a paid-tier feature. On CE, keep the human merge as the approval, and let Zaude's audit gate and review panel produce the evidence before it.

### Runners in their own CT

CI runs arbitrary code from branches, including branches an agent wrote. So the runner never shares a CT with GitLab or Claude.

- **Minimum and recommended tiers:** CT `220`, unprivileged, `nesting=1,keyctl=1`, Docker executor, registered with a runner authentication token (`glrt-…`) created in the GitLab UI.
- **Dream tier:** make the runner a **VM**. Untrusted builds deserve a kernel boundary, not a shared one.
- Tag the runner and use **protected** runners for jobs that deploy or read secrets, so only protected branches reach them.
- Details: [`templates/infra/gitlab-runner.md`](../templates/infra/gitlab-runner.md).

### Mirroring rules: what may go to GitHub, and what never does

GitLab CE supports **push mirroring** to GitHub.

| Group | Contents | Mirror to GitHub? |
|---|---|---|
| `public/` | open-source and publishable repos | yes, push mirror, set up by an admin |
| `private/` | client work, internal tools, infra code, the Zaude vault | **never** |

How the rule is held on the server, not by memory:

1. In the Admin area, turn off "Allow project maintainers to configure repository mirroring". Only admins can create a mirror.
2. The GitHub credential for a mirror is a fine-grained token scoped to that one GitHub repo. It is stored in the mirror config by the admin. It is never in OpenBao paths that Claude can read, and never in the Claude CT.
3. The `egress` proxy allows `github.com` from `gitlab`. Claude's own GitHub access, if any, covers only public repos.
4. A weekly Hermes cron job lists every project's remote mirrors through the GitLab API and reports any mirror outside `public/`. It reports; it does not delete.

---

## 9. Backups

**Why Proxmox Backup Server (PBS).** It provides incremental, deduplicated, client-side encrypted backups of every CT, with verify jobs, prune and garbage collection, and sync to a second PBS off-site. `vzdump` to a separate disk or NAS is the simpler fallback for the minimum tier.

| What | How | When | Keep |
|---|---|---|---|
| All CTs | Proxmox backup job to PBS storage, `snapshot` mode | nightly 02:30 | 7 daily, 4 weekly, 6 monthly |
| OpenBao data | `bao operator raft snapshot save` to a dir the CT backup includes | hourly | 48 |
| GitLab | `gitlab-backup create` (repos, DB, uploads) **plus** `/etc/gitlab/gitlab-secrets.json` and `gitlab.rb` (not in the backup archive) | nightly, before the CT backup | 7 |
| Host config | `/etc/pve`, `/etc/network/interfaces`, firewall files | nightly | 30 |
| Off-site | PBS sync job to a second PBS, or a remote datastore | daily | per your retention |

Rules:

- **Separate storage.** A backup on the same ZFS pool as the guests is a snapshot, not a backup. Use PBS on another machine, or at least on other disks.
- **Encrypt.** Use a PBS client-side encryption key. Keep a paper or offline copy of the key, because a lost key means lost backups.
- **Restore tests are part of the system.** Monthly, Hermes (after an approval card) restores the latest backup of one CT, in rotation, to a **new** ID on an isolated bridge, boots it, runs a health check and records the result. A backup that has never been restored is a hope, not a backup. A sample is in [`templates/infra/backup/`](../templates/infra/backup/backup-jobs.sh).

---

## 10. Monitoring

| Layer | Tool | Notes |
|---|---|---|
| Host and guest metrics | Prometheus + `prometheus-pve-exporter` (a read-only `PVEAuditor` token) + `node_exporter` in each CT | the Proxmox API exposes per-guest CPU, memory, disk and network |
| App metrics | GitLab's built-in Prometheus endpoints; OpenBao `/v1/sys/metrics` | scraped from `monitor` |
| Logs | Loki, fed by Grafana Alloy in each CT | include the OpenBao audit log and Hermes and Claude session logs |
| Dashboards | Grafana | only over the VPN |
| Alerts | Alertmanager to the ops chat **and** to Hermes | humans see every alert; Hermes triages and proposes |
| Proxmox native | built-in notifications (backup failures, replication, updates) | a second channel independent of Prometheus |

Alert on these at minimum: OpenBao sealed; a backup failed or is missing for more than 26 h; a disk more than 85 % full; ZFS pool degraded; a restore test older than 35 days; a CT down; certificate expiry under 14 days; and Claude CT egress denials spiking (a sign of injection or a missing allowlist entry).

---

## 11. Updates and patching

| Component | How | Who |
|---|---|---|
| Proxmox host | `apt update && apt full-upgrade` (Proxmox docs: never plain `apt upgrade` on PVE); the no-subscription or enterprise repo | **human**, announced; reboot in the window |
| Major PVE versions | run the version's `pveXtoY` checklist script first; follow the upgrade guide | human; treat it like any framework upgrade under Zaude's announce rule |
| CT base OS | `unattended-upgrades` for security updates; Hermes runs a weekly window for the rest, with a snapshot first | Hermes, with an approval card |
| GitLab | follow GitLab's required upgrade path stops; back up first | Hermes proposes, human approves |
| OpenBao | read the release notes; take a raft snapshot first; then restart and unseal | human, or Hermes with an approval card |
| Claude Code, Zaude, Hermes | their own update commands; pin versions on the line you ship from | the session owner |

Every patch follows the same pattern: snapshot, patch, health check, keep or roll back. The snapshot name goes in the approval card's Rollback line.

---

## 12. Sizing tiers

Model API usage (Claude, Hermes's model, review seats) is metered separately and usually costs more than the hardware. Budget for it.

| | Minimum | Recommended | Dream |
|---|---|---|---|
| CPU | 8 cores | 16 cores | 24–32 cores |
| RAM | 32 GB | 64 GB ECC | 128–256 GB ECC |
| Guest storage | 1 TB NVMe (single disk) | 2× 2 TB NVMe, ZFS mirror | 2× 4 TB NVMe ZFS mirror for guests + separate mirror for bulk |
| Backup | `vzdump` to a USB disk or NAS | PBS on a separate small machine | PBS on separate hardware + off-site PBS sync |
| Network | 1 GbE | 2.5 GbE | 10 GbE, UPS with a graceful-shutdown hook |
| OpenBao unseal | Shamir | transit (second small machine) or cloud KMS | HSM / PKCS#11 or transit on separate hardware |
| CI runner | CT | CT | VM |
| Claude CTs | 1 | 1 | 2+ (one per parallel builder) + a review CT |
| Proxmox subscription | none (no-subscription repo) | optional | enterprise repo |

At the minimum tier, trim GitLab to 4 GB, and run monitoring with short retention or skip Loki.

---

## 13. Day-1 build order

The order matters. Secrets before agents, backups before data, VPN before anything is reachable.

1. [ ] Install Proxmox VE. ZFS mirror if you have two disks. Turn on 2FA for `root@pam`. Choose the package repo.
2. [ ] Create `vmbr1` and `vmbr2`. Enable the datacenter firewall with an inbound rule for the VPN only ([`templates/infra/firewall/`](../templates/infra/firewall/cluster.fw)).
3. [ ] CT `100 edge`: WireGuard or Tailscale. Confirm you can reach `8006` over the VPN. Then close every other public port.
4. [ ] Backup target: PBS or the `vzdump` storage. Add the storage. Schedule the job ([`templates/infra/backup/`](../templates/infra/backup/backup-jobs.sh)).
5. [ ] CT `140 egress`: proxy with the allowlist. Set NAT for `egress` only.
6. [ ] CT `110 openbao`: install, enable the **audit device first**, initialise, store recovery shares offline, pick an unseal method.
7. [ ] In OpenBao: KV v2 at `kv/`, the SSH CA at `ssh/`, the policies, the AppRoles ([`templates/infra/openbao/`](../templates/infra/openbao/approle-setup.sh)).
8. [ ] CT `130 monitor`: Prometheus, Alertmanager, Loki, Grafana. Add the `PVEAuditor` token. Confirm that an alert reaches the ops chat.
9. [ ] CT `210 gitlab`: install Omnibus; set up admin 2FA, the `public/` and `private/` groups, instance mirroring set to admin-only, and the protected branch defaults.
10. [ ] CT `220 runner`: register with a runner token; mark it protected and tagged.
11. [ ] In OpenBao: the JWT auth method for GitLab CI (JWKS from your GitLab).
12. [ ] CT `200 claude`: create the `claude` user, Bao Agent, `apiKeyHelper`, the git credential helper, Claude Code, Zaude, the hooks with off-limits set to the management subnet.
13. [ ] CT `120 hermes`: install Hermes Agent; create the Proxmox role, user and token; set approvals, the approvers, the gateway allowlist; set up the cron jobs.
14. [ ] Take the first full backup. **Restore one CT to a new ID and boot it.** Record the result.
15. [ ] Run Zaude's first session in the Claude CT (`/zstart` or `/start`). Push a test branch to GitLab. Confirm that a push to `main` is refused.
16. [ ] Write down the break-glass procedure: who holds the unseal shares, the `root@pam` password and the PBS encryption key, and where.

---

## 14. How it maps to the Zaude workflow

| Zaude piece | Where it lives here | What the infrastructure adds |
|---|---|---|
| Kernel, signed trace, `/z*` commands ([docs/15](./15-kernel.md)) | Claude CT, per project | per-project HMAC keys stay in the CT and are covered by nightly backups |
| Workflow layer: vault, session hooks, `/start` `/wrap` ([docs/04](./04-vault.md), [docs/06](./06-hooks.md)) | Claude CT; the Zaude vault repo on GitLab `private/` | the vault never mirrors to GitHub |
| Announce-and-pause ([docs/11](./11-best-practices.md#on-destructive-actions)) | Claude sessions | Hermes approval cards apply the same contract to infrastructure actions, and deny on timeout |
| `no-offlimits-host.py` | Claude CT | backed by topology: the management subnet is unroutable from `vmbr2` |
| `audit-gate.py`, merge bar ([docs/19](./19-field-workflow.md)) | Claude CT | backed by GitLab protected branches: the push is refused on the server |
| "Safety from facts, not text" ([docs/19](./19-field-workflow.md)) | everywhere | Proxmox roles, OpenBao policies and GitLab permissions are the facts; prompts and hooks are the second layer |
| "No LLM crons"; `cheap_watch.py` | Hermes cron or a systemd timer | run watchers as plain scripts. Use Hermes's model only when a watcher prints a change. |
| Review seats (`/zcodex`, `/zglm`, `/zkimi`, `/zopencode`) | Claude CT, or a dream-tier review CT | their API endpoints go on the egress allowlist; their keys come from OpenBao, not dotfiles |
| Evidence ledger (`templates/loop/TIER4_LEDGER.md`) | the project repo | backup restore tests and patch windows record evidence in the same style |
| Secrets rule (never echo a secret) | Claude CT | secrets arrive through Bao Agent into `tmpfs` with short TTLs, and the audit log shows each read |

---

*Sources: Proxmox VE admin guide (`pct`, firewall, user management and API tokens, backup and restore, Proxmox Backup Server); OpenBao documentation (seal, AppRole, JWT/OIDC auth, agent, audit devices, raft snapshots); GitLab CE documentation (protected branches, push mirroring, runners, CI ID tokens, backup and restore); Hermes Agent documentation and `SECURITY.md` (<https://github.com/NousResearch/hermes-agent>); Claude Code documentation (settings, `apiKeyHelper`, network configuration).*
