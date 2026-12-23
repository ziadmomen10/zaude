# 15 — The enforcement kernel

The kernel is a deterministic, stdlib-only Python program that gates Claude Code's tools so the workflow is *enforced*, not merely honored. It lives in `kernel/` + `bin/` + `policy/policy.json` and installs into `~/.zaude/`. The workflow layer (vault, session hooks, workflow commands; chapters 02–14) is optional and runs alongside it.

## The thesis

**Hooks enforce, skills suggest — if it matters, it's in a hook.** A slash command can still be skipped ("just ship it" → no review), so the kernel turns the *whole workflow* into a hook-enforced state machine: the LLM may *request* a tool; a `PreToolUse` hook decides whether it's allowed based on where the work is in its lifecycle.

## Pieces

### Workflow state machine
`Intake → Clarified → Prioritized → Planned → Designed → RiskClassified → Approved → Implemented →
Tested → Reviewed → Verified → Shippable → Released → Closed`. Each transition is COMMITTED by a
slash command (`/zclarify`, `/zdesign`, `/zapprove`, …); agents only draft the content. A command
refuses if the input state is wrong or the required artifact is missing.

### Tamper-evident trace (the source of truth)
`.zaude/trace.jsonl` is append-only. Every row carries a sequence number, the SHA-256 hash of the
previous row, and an HMAC keyed by a per-project key stored **outside the repo** (`~/.zaude/keys/`).
A hand-appended forged transition (e.g. faking "Approved") breaks the chain and **fails closed**.
`state.json` is a *projection* rebuilt from the trace — `zaude repair` rebuilds it, `zaude
trace-verify` validates the chain + MAC + legal replay. If the conversation summary disagrees with
the trace, the **trace wins**.

### Risk-scaled gates (light by default)
The kernel keeps a small set of load-bearing gates and lets everything else flow:

- **design-before-impl** — blocks source edits before design+approval **only for T3/T4** (auth,
  migrations, prod, security, destructive). Low/unclassified work codes freely.
- **deploy-needs-release-token** — deploy/publish-shaped commands are blocked until `/zship` issues a
  token (only after a clean review + verification). This is a **heuristic tripwire** for the common
  deploy commands, not an un-escapable boundary — the real boundary is the state machine (you can't
  reach a token without the chain). See the [threat model](./18-threat-model.md).
- **protect-`.zaude`** — no tool may edit the kernel's own trace/state (never waivable); covers the
  Edit-family tools and a Bash-write tripwire.
- **evidence** — `fast-ship` and `/zship` refuse unless the **recorded** test exit code is 0. The
  exit code is **driver-attested** (the kernel doesn't run your tests); the `evidence-verifier`
  agent cross-checks that "done" claims are backed by real apply-evidence.

Bypassing a gate requires an explicit, logged `/zwaive` (lifecycle-state protection excepted). The
default project mode is **shadow** (logs would-deny, blocks nothing) until you promote to **enforce**.

### Risk-tier fast lane
For small/low-risk work, `/zfast` auto-completes Intake→Approved in one command (the full chain is
still recorded in the trace), and `/zfast-ship` does Approved→Released in one — but **refuses to
ship if the tests didn't pass**. Twelve steps collapse to two; the safety gate stays.

### GitHub Projects v2 PM layer
`/zintake` drops an idea in your **Intake** column. `/zpromote` turns it into a Feature (user story
+ acceptance criteria + child tech-tasks/bugs, distinguished by `type:` labels) and moves it to
Backlog. The board is a projection of the signed trace; `/zpm-sync` pushes, `/zpm-pull` reconciles
your GitHub edits back (PM-wins for business fields; both-changed → recorded conflict), `/zpm-mirror`
writes `vault/<slug>/backlog.md` + the memory index. The PAT lives only in `~/.zaude/secrets`.

### Config-driven generator
One `policy.json` is the canonical config **for the generated surface** — `zaude gen` renders the
slash commands, the capability agents (`evidence-verifier`, `supply-chain-auditor`), and the
`PreToolUse` hook block into a staging dir. Note: the **runtime enforcement facts** (the gate set,
the `HIGH_RISK={T3,T4}` tiers, the 14-state lifecycle) are **hardcoded in the stdlib kernel**, not
loaded from `policy.json` at runtime — so the kernel runs even if `policy.json` is absent, and
`policy.json` mirrors (rather than drives) those facts. Only `dispatch.required_agents` is
drift-locked to the kernel by a test. `zaude install --yes` wires them into `~/.claude` under a `z` prefix (so they don't clobber
your existing `/start`/`/ship`), snapshotting first; `zaude uninstall` reverses it from a manifest.

## Install, update, uninstall

See [02 — Installation](./02-installation.md#kernel).

## Command reference

The complete `/z*` list (generated from `policy/policy.json`) and the CLI-only commands are in [the Guide, Part 13](../GUIDE.md#part-13--command-reference).
