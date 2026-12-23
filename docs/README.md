# Zaude documentation

Start with the [README](../README.md) quick start, then [the Guide](../GUIDE.md) for the full workflow. The chapters below go deeper. Zaude has two layers: the **kernel** (signed state machine, `/z*` commands) and the optional **workflow layer** (vault, session hooks, workflow slash commands). The field workflow is an opt-in set of hooks, loop tools and templates on top of the workflow layer.

| # | Chapter | Layer |
|---|---|---|
| 01 | [Introduction](./01-introduction.md) | Both |
| 02 | [Installation](./02-installation.md) | Both |
| 03 | [Architecture](./03-architecture.md) | Workflow layer |
| 04 | [Vault pattern](./04-vault.md) | Workflow layer |
| 05 | [Slash commands](./05-commands.md) | Workflow layer |
| 06 | [Hooks](./06-hooks.md) | Workflow layer |
| 07 | [Memory System](./07-memory.md) | Workflow layer |
| 08 | [Agents](./08-agents.md) | Both |
| 09 | [MCP Servers](./09-mcps.md) | Both |
| 10 | [The session lifecycle — a walkthrough](./10-workflow.md) | Workflow layer |
| 11 | [Philosophy & best practices](./11-best-practices.md) | Workflow layer |
| 12 | [Troubleshooting](./12-troubleshooting.md) | Both |
| 13 | [Customizing Zaude for your workflow](./13-customization.md) | Both |
| 14 | [Auto-sync: propagating framework improvements back to Zaude](./14-auto-sync.md) | Workflow layer |
| 15 | [The enforcement kernel](./15-kernel.md) | Kernel |
| 16 | [The Operator-Learning Layer (Persona + Collective Memory)](./16-operator-learning-layer.md) | Kernel |
| 17 | [Agent ecosystem: which agents Zaude recommends, and why](./17-agent-ecosystem.md) | Kernel |
| 18 | [Threat model: what Zaude defends, and what it doesn't](./18-threat-model.md) | Kernel |
| 19 | [Field workflow: running an AI-led product with autonomous agents](./19-field-workflow.md) | Field workflow (opt-in) |
| 20 | [Reference infrastructure: Proxmox, a Claude CT, Hermes, OpenBao and GitLab](./20-reference-infrastructure.md) | Reference (optional) |

Release history is in the [CHANGELOG](../CHANGELOG.md).
