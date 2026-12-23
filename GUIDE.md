# The Zaude Guide — from zero to shipping like the operator

> **Don't vibe code. Zaude code.**

This is the one document to read if you know **nothing** about Zaude and want to end up driving it the way its author does: describing work in plain language, letting a signed state machine keep you honest, shipping only with evidence, and never losing context between sessions.

It is written for a **builder** — someone who ships software with Claude Code — not for a framework developer. Everything in here matches the kernel as it actually behaves on the current `main` (release **3.1.0**, kernel **v0.2.0**), not as older docs remember it. Where the kernel is honest about its own limits, this guide is too.

**How to read it:**

| You want | Read |
|---|---|
| The 10-minute mental model | [Part 1](#part-1--what-zaude-is-and-is-not) + [Part 2](#part-2--the-mental-model) |
| To install it and ship your first change today | [Part 3](#part-3--install) → [Part 5](#part-5--tutorial-your-first-shipped-change) |
| To understand every state, gate, and refusal | [Part 6](#part-6--the-lifecycle-in-full) → [Part 9](#part-9--the-review-panel) |
| To run it hands-off like the author | [Part 11](#part-11--the-autonomous-loop--the-operators-playbook) |
| A lookup table of every command | [Part 13](#part-13--command-reference) |
| Something is refusing / broken | [Part 14](#part-14--troubleshooting--faq) |

---

## Part 1 — What Zaude is (and is not)

Zaude is the **autonomous, self-governing layer on top of Claude Code** for people who ship to production. It is not a plugin and it never calls an LLM API (the only network egress is what you configure: GitHub board sync, updates, and the review-seat CLIs you log into). It is a small, **stdlib-only Python kernel** installed at `~/.zaude/`, plus a few Claude Code hooks and generated slash commands.

The one-sentence architecture: **the LLM narrates; the kernel decides.**

Four problems it exists to fix — the four walls every serious Claude Code user hits:

| Wall | What it feels like | What Zaude does about it |
|---|---|---|
| **Amnesia** | Every session starts from zero; yesterday's reasoning is gone | A signed trace + vault projection + a mandatory session log; `/zstart` resumes losslessly |
| **No gates** | The model ships whatever it just wrote, reviewed by itself | A 14-state lifecycle whose transitions **refuse** out of order; risky work needs design + approval first |
| **Confident lying** | "Done!" with no proof; tests that never ran | Evidence artifacts recorded in a tamper-evident trace; done means **done-with-evidence** |
| **Self-review bias** | The same model that wrote the code says it's fine | A model-diverse review panel: Claude's own review agents (the "lenses") + Codex + OpenCode + Kimi + GLM |

What Zaude is **not**:

- **Not a wrapper or an agent framework.** Claude Code stays exactly Claude Code. Zaude adds hooks and commands; you can kill it instantly (`~/.zaude/disabled` or `ZAUDE_DISABLE=1`) and Claude Code behaves as if it were never there.
- **Not a cloud service.** Everything is local files: a trace, some JSON artifacts, markdown. No telemetry, no server.
- **Not a prompt pack.** The lifecycle and gates are **hardcoded in the kernel** and enforced by hooks. Prompts suggest; the kernel refuses. *Hooks enforce. Skills suggest.*

---

## Part 2 — The mental model

Ten minutes here saves hours later. Zaude is five ideas:

### 2.1 The signed trace is the source of truth

Every project Zaude manages gets a `.zaude/trace.jsonl` — an **append-only log** where every row carries a sequence number, the SHA-256 hash of the previous row (a hash chain), and an HMAC signed with a per-project key stored **outside the repo** (`~/.zaude/keys/`). Hand-edit a row, or forge a transition, and replay **fails closed**.

Everything else you see — `state.json`, the vault's `current-state.md`, the GitHub board, the memory index — is a **rebuildable projection** of that trace. If a conversation summary and the trace disagree, the trace wins.

### 2.2 Work walks a state machine it cannot skip

The lifecycle is 14 linear, forward-only states:

```
Intake → Clarified → Prioritized → Planned → Designed → RiskClassified →
Approved → Implemented → Tested → Reviewed → Verified → Shippable → Released → Closed
```

Each transition is committed by one command, requires the previous state, and writes an evidence artifact. Run `/zship` while the work is still `Tested` and the kernel **refuses, telling you which state or artifact is missing**. Refusals are the product working, not breaking — and `/znext` always names the next legal command.

Twelve steps sounds heavy — it isn't, because of **flows** and the **fast lane** ([Part 7](#part-7--adaptive-flows--the-fast-lane)): small work collapses Intake→Approved in one signed step, and non-build work (audits, research) honestly records the stages that don't apply.

### 2.3 Gates scale with risk

You classify each piece of work `T0`–`T4`. Most gates only engage at **T3/T4** (auth, migrations, prod, destructive). Low-risk work codes freely; risky work is forced through design → approval before source edits, and through the full review panel before a clean bill.

### 2.4 You drive it with plain language

A `UserPromptSubmit` hook routes every plain request to the right command and tags a safety mode (`auto` / `propose` / `confirm`). You type a `/zcommand` only to override. Destructive things **structurally cannot auto-run**.

### 2.5 It remembers — you, and the work

Three memory layers, all local and operator-private: the **vault** (human-readable project knowledge), **collective memory** (`/zremember` / `/zrecall` lessons), and the **persona** (`/zpersona` — a distilled "decide as the operator would" profile that autonomous mode loads first).

The whole system on one diagram:

```mermaid
flowchart TD
    subgraph you["You"]
        P["plain-language request"]
    end
    subgraph claude["Claude Code session"]
        R["UserPromptSubmit hook\nintent router: auto / propose / confirm"]
        L["LLM + agents\n(narrate, draft, implement)"]
    end
    subgraph kernel["Zaude kernel (~/.zaude, stdlib Python)"]
        SM["14-state lifecycle\ntransitions refuse out-of-order"]
        G["PreToolUse gates\nrisk-scaled, fail-closed on forgery"]
        T[("signed trace\nhash chain + HMAC")]
    end
    subgraph proj["Projections (rebuildable)"]
        V["vault/ current-state.md,\nsessions/, decisions.md"]
        B["GitHub board\n6-column pipeline"]
        S["state.json"]
    end
    PAN["review panel\nClaude lenses + Codex + OpenCode + Kimi + GLM"]
    P --> R --> L
    L -->|"commands"| SM --> T
    L -.->|"edits code"| G
    G -->|"reads state"| T
    T --> V & B & S
    SM -->|"T3/T4 review"| PAN
    style you fill:#16161e,stroke:#5e6ad2,color:#f7f8f8
    style claude fill:#1a1b2e,stroke:#5e6ad2,color:#f7f8f8
    style kernel fill:#0f1011,stroke:#10b981,color:#f7f8f8
    style proj fill:#191a1b,stroke:#8a8f98,color:#f7f8f8
    style PAN fill:#1a1b2e,stroke:#10b981,color:#f7f8f8
```

---

## Part 3 — Install

**Prerequisites:** Claude Code, `git`, Python 3. Nothing else — the kernel has zero dependencies.

### 3.1 Install the kernel

macOS / Linux / WSL:

```bash
git clone https://github.com/ziadmomen10/zaude
bash zaude/install-zaude2.sh                        # lay the kernel into ~/.zaude
python "$HOME/.zaude/bin/zaude.py" gen              # render the /z* commands + agents (staging)
python "$HOME/.zaude/bin/zaude.py" install --yes    # wire them into ~/.claude (z-prefixed)
```

Windows (PowerShell):

```powershell
git clone https://github.com/ziadmomen10/zaude
powershell -ExecutionPolicy Bypass -File zaude\install-zaude2.ps1
python "$HOME\.zaude\bin\zaude.py" gen
python "$HOME\.zaude\bin\zaude.py" install --yes
```

`gen` only **stages** files into `~/.zaude/generated/` — it never touches your live config. `install --yes` first snapshots the parts of `~/.claude` it will touch (`agents/`, `commands/`, `settings.json`) into `~/.zaude/restore-points/`, then wires in the commands (prefixed `z`, so `/zship` never collides with your own `/ship`), the agents, and the hook block. Run `install` without `--yes` to see a dry-run plan.

> **Version note.** The release is **3.1.0**; the **kernel** is versioned separately (`kernel/CURRENT` = **v0.2.0**). `install-zaude2.*` installs the kernel. `install/install.sh` / `install/install.ps1` install the optional **workflow layer**: the vault, the session hooks, the nine workflow slash commands (`/start`, `/build`, `/review`, `/ship`, `/wrap`, `/decision-map`, `/e2e-test`, `/microscope` and `/zaude-push`) and the field-workflow guard hooks. See [docs/02](./docs/02-installation.md).

### 3.2 Optional: light up the extras

| Extra | How | What it unlocks |
|---|---|---|
| GitHub board | PAT into `~/.zaude/secrets/github-pat` | `/zpm-init`, `/zpm-sync` — the 6-column Projects board |
| Codex seat | `codex login` | GPT-family review seat |
| OpenCode seat | `opencode auth login` | provider-agnostic seat (Gemini / GPT / local) |
| Kimi seat | `kimi login` | Moonshot `kimi-for-coding` seat |
| GLM seat | z.ai key into `~/.zaude/secrets/zai` | Zhipu/GLM seat (via the `claude-glm` drop-in) |

Each seat is that vendor's **own CLI**, installed separately per its docs — Zaude just calls it headlessly. After authenticating, confirm the seat is live: `/zcodex`, `/zopencode`, `/zkimi`, `/zglm` each report availability, token state, and retry window.

Zero external seats is fine — Claude's own review lenses still run. Add seats one at a time; each one you add makes a clean review harder to fake.

### 3.3 Update / uninstall

```bash
python "$HOME/.zaude/bin/zaude.py" update --source https://github.com/ziadmomen10/zaude
python "$HOME/.zaude/bin/zaude.py" uninstall     # manifest-driven, reversible via restore-points
```

**Kill switches** (instant, no uninstall): create the file `~/.zaude/disabled` — bash `touch ~/.zaude/disabled`, PowerShell `New-Item -ItemType File $HOME\.zaude\disabled` — or set `ZAUDE_DISABLE=1`. Both hooks check this first and go silent. Delete the file to re-enable.

---

## Part 4 — Your first project: onboard, shadow, enforce

The kernel **ignores every directory that isn't onboarded**. Claude Code behaves completely normally in your other projects.

```bash
cd ~/my-app && claude
> /zonboard --mode shadow      # scaffold + WATCH: logs what it would gate, blocks nothing
```

`/zonboard` scaffolds four things (idempotent — it adopts what already exists):

1. **`.zaude/`** — the state machine: `project.json` (the marker), `trace.jsonl`, `artifacts/`, `state.json`.
2. **`vault/<slug>/`** — human-readable knowledge: `CLAUDE.md`, `current-state.md`, `decisions.md`, `open-questions.md`, `spec.md`, `sessions/`, `memory/memory-index.jsonl`.
3. **git** — `git init` if needed, plus `.gitignore` entries for the private bits (`persona/`, `memory/`, seat caches, lock files). The trace itself is tracked — it's your audit log.
4. **PM** — a local offline backlog, ready to sync to GitHub when you add a PAT.

**Shadow first, enforce when you trust it.** In `shadow` mode every gate decision is logged (`.zaude/hooklog.jsonl`) but nothing is blocked. Watch it for a day, then flip the project to `enforce`:

```bash
> /zonboard --mode enforce     # the flip is APPLIED, echoed from the marker, and signed
                               # into the trace as a mode_change row
```

Three properties worth knowing: re-running `/zonboard` **without** `--mode` never changes the mode (a routine re-scaffold can't silently un-shadow you); the echoed `mode=` is read back from the marker, never from what you asked for; and a present-but-corrupt marker makes onboard **refuse** — it's tamper evidence the hook fails closed on, recoverable only via an explicit `zaude init --force`.

Then confirm with `/zstatus`. Check where you stand any time: `/zstatus` (state, tier, artifacts, waived gates) and `/zdoctor` (trace integrity, kernel drift, plus a codex-seat probe).

> **The rule you should internalize:** on an onboarded project, nothing — not you, not the model — may hand-edit `.zaude/`. That gate is **never waivable**. `current-state.md` and `decisions.md` in the vault are generated projections; regenerate them with `/zvault-sync`, don't edit them.

---

## Part 5 — Tutorial: your first shipped change

This is the complete newcomer path, exactly as it plays out in a session. Say you want to add input validation to a signup form.

**1. You say it — in plain language.** (The only thing *you* type in this whole tutorial is this sentence and the wrap at the end.)

```text
> small fix: validate emails on the signup form

[Zaude route] intent=/fast  mode=propose  confidence=0.62
```

The router matched your phrasing ("small fix" is one of its trigger phrases) to a command and a safety mode. `propose` means: Claude does the work and keeps going, hard-stopping only on real risk. You didn't type a command, and you don't have to — everything below happens in the same session, driven by Claude, visible to you. (When your phrasing matches no known trigger, the router stays **silent** — below its 0.55 confidence band it says nothing rather than guess, and Claude simply proceeds normally.)

**2. Claude opens the fast lane** — one signed step from idea to "approved, code now":

```text
/zfast --note "email validation on signup" --tier T1

fast-lane (T1): Intake -> Approved in one step — coding unblocked. 'email validation on signup'
```

`T1` means routine risk — the tier scale is in [Part 6.1](#part-6--the-lifecycle-in-full); what matters here is that the fast lane **refuses T3/T4**, so risky work can't sneak through it. (For task-*shaped* work — a bugfix, an audit, research — `/zflow --type bugfix` does the same collapse but remembers what kind of work it is. [Part 7](#part-7--adaptive-flows--the-fast-lane).)

**3. Claude implements, and runs the real tests.**

```text
$ npm test
  … 12 passing (1.4s) — exit 0
```

The kernel never runs your tests itself — it records what the session attests. So the exit code that matters is the **real** one from the real run. Lying to your own audit log defeats the point of having one.

**4. Claude ships through the fast gate.**

```text
/zfast-ship --tested-exit 0 --deploy-id d-2026-001

fast-ship (T1): Approved -> Released. tests passed (exit 0); deploy token issued.
```

`/zfast-ship` jumps `Approved -> Released` in one signed step but keeps the gate that matters: **it refuses if the test exit code attested at ship time (`--tested-exit`) isn't 0**, and it refuses high-risk tiers. The *release token* is a one-hour pass (the TTL isn't printed, but it's real) that unblocks deploy-shaped commands — without it, the deploy gate blocks them ([Part 6.2](#part-6--the-lifecycle-in-full)).

Notice what the fast lane did **not** do: it never visited `Implemented`, `Tested`, or `Reviewed`. Those intermediate states are the **full chain** — `/zimplement → /ztest → /zreview → /zverify → /zshippable → /zship` — which bigger or riskier work walks instead ([Part 6](#part-6--the-lifecycle-in-full)), with the model-diverse panel engaged at T3/T4 ([Part 9](#part-9--the-review-panel)). Size picks the path; both paths are signed.

**5. You wrap the session.**

```text
> /zwrap
```

Wrap runs the final review, projects the trace into the vault, and writes the **session log** — TL;DR, what happened with evidence anchors, what's in flight, leftovers, a next-session runbook ([Part 10](#part-10--memory-persona--session-continuity)). Next time, `/zstart` reads it back and you resume exactly where you stopped.

That's the whole loop: **say it → route → signed steps → evidence → ship → wrap.** Everything else in this guide is depth on the parts you just used.

---

## Part 6 — The lifecycle in full

The spine, with what each transition needs and writes. Every command refuses (exit 3) unless the project is in the **From** state.

| From → To | Command | Writes | Notes |
|---|---|---|---|
| (new idea) → Intake | `/zintake` | intake row (`ZI-NNN`) | the entry point; also the board's first column |
| Intake → Clarified | `/zclarify --acceptance "…"` | `requirements.json` | requirements + acceptance criteria |
| Clarified → Prioritized | `/zprioritize --decision "…"` | `priority.json` | the PO call: why now |
| Prioritized → Planned | `/zplan --steps "a,b,c"` | `plan.json` | ordered steps |
| Planned → Designed | `/zdesign --approach "…" --decision D-…` | `design.json` | design + decision id |
| Designed → RiskClassified | `/zclassify-risk --tier T0..T4` | `risk.json` | tier is by convention; `{T3,T4}` = high risk (hardcoded) |
| RiskClassified → Approved | `/zapprove --by "…"` | `approval.json` | unlocks source edits for high-risk work |
| Approved → Implemented | `/zimplement` | `impl.json` | "code is underway/done" |
| Implemented → Tested | `/ztest --run "…"` (or `--cmd "…" --exit N`) | `test-results.json` | `--run`: the **kernel executes it** and records the real exit; non-zero **refuses** unless `--allow-fail "reason"` (see honesty note) |
| Tested → Reviewed | `/zreview --summary "…" --unresolved N` | `review-ledger.json` | run the panel first; `--unresolved` = open CRITICAL/HIGH count |
| Reviewed → Verified | `/zverify --built … --health … --probe …` | `verification.json` | live verification evidence, not vibes |
| Verified → Shippable | `/zshippable` | `shippable.json` | quality-gate aggregate |
| Shippable → Released | `/zship --deploy-id … --rollback "…"` | release token (1h) | **refuses** unless review has 0 unresolved CRITICAL/HIGH **and** verification exists |
| Released → Closed | `/zclose` | `handoff.json` | done, with a paper trail |

Helpers: `/zstatus` (where am I), `/znext` (the next legal command — flow-aware), `/zdod` (has this work reached done-with-evidence).

### 6.1 Risk tiers

`T0`–`T4`, set at `/zclassify-risk`. The kernel hardcodes `HIGH_RISK = {T3, T4}`:

| Tier | Means | What changes |
|---|---|---|
| T0–T2 | routine → moderate | code freely; Claude-lens review; fast lane available |
| T3 | risky (auth, migrations, prod-adjacent) | source edits **blocked before Approved**; full panel on clean review; **fast lane and flows refuse** |
| T4 | destructive / irreversible | same as T3, plus autonomous engines hard-stop for operator approval |

### 6.2 Gates — what enforces, what suggests

Two very different enforcement layers. Knowing which is which is what "honest by design" means:

| Gate | Layer | Waivable? | What it does |
|---|---|---|---|
| state-machine legality | kernel commit | **No** | wrong-state transitions refuse, forged rows fail closed |
| `protect-zaude` | PreToolUse hook | **No** | nothing may write under `.zaude/` |
| `protect-vault-projection` | PreToolUse hook | Yes | blocks hand-edits of `current-state.md` / `decisions.md` |
| `design-before-impl` | PreToolUse hook | Yes | blocks source edits before Approved — **only at T3/T4** |
| `deploy-needs-release-token` | PreToolUse hook | Yes | deploy/publish-shaped Bash blocked without a live token — a **tripwire**, not a wall |
| ship evidence | `/zship` command | test-exit part: `/zwaive --gate test-evidence` | 0 unresolved CRITICAL/HIGH + verification artifact + present, passing (or allow-failed) test evidence — or refuse |
| fast/flow evidence | `/zfast-ship`, `/zflow-finish` | **No** | test exit attested at ship time (`--tested-exit`) must be 0, or refuse |
| test evidence | `/ztest` command | explicit `--allow-fail "reason"` | non-zero exit refuses the transition; `--run` executes the command in-kernel and records the real exit |
| panel completeness | `/zreview` (T3/T4, clean) | ack, not waiver | an available seat can't be silently skipped |

`/zwaive --gate <id> --reason "…" --by "…"` bypasses **only the three waivable hook gates**, and the waiver is itself a signed trace row — a paper trail, not a hole. It cannot bypass state legality, `.zaude` protection, or the ship/fast-ship evidence checks. Nothing bypasses those.

> **An honesty note on `/ztest`.** Two lanes. **`--run "<cmd>"`**: the kernel executes the command itself (output spooled to disk, tail recorded, tree-killed on timeout) and writes the **real** exit code as `attested_by: kernel` — it also refuses to even start the run if the lifecycle state is wrong. **`--cmd/--exit`**: *driver-attested* — the driver (the Claude session operating the kernel) records what it observed. In **both** lanes a non-zero exit **refuses the transition** unless you record an explicit `--allow-fail "<reason>"`, and `/zship` fails closed on missing or failing test evidence (escape for legacy traces: a logged `/zwaive --gate test-evidence`). The `evidence-verifier` agent cross-checks "done" claims on top. Prefer `--run`; the system makes honesty cheap and dishonesty visible *and recorded*.

---

## Part 7 — Adaptive flows & the fast lane

Not everything is a feature build. Forcing an audit through "Designed → RiskClassified → …" produces ceremony, not safety. **Flows** fix this: `/zflow --type <t>` opens Intake → Approved in one signed step, records the non-applicable stages honestly (`n/a`), and remembers the task type so the terminal is right:

| Flow type | Real-work stages | Terminal | Release token? |
|---|---|---|---|
| `build` (default) | the full chain | Released | **Yes** |
| `bugfix` | reproduce → fix → test → review → verify → ship | Released | **Yes** |
| `audit` | scope → investigate → evidence → report | Reviewed | No |
| `research` | question → investigate → findings → report | Reviewed | No |
| `grooming` | intake → dedupe → rank → publish | Reviewed | No |

`/zflow-finish --type <t>` closes the flow to its terminal. For **release-terminal** flows (build/bugfix) it keeps the evidence gate — `--tested-exit` must be present and `0` — and mints the release token. Reviewed-terminal flows (audit/research/grooming) issue **no token**: an audit that "ships" would be a lie.

The **fast lane** is the same idea for size instead of shape: `/zfast` (Intake→Approved, refuses T3/T4) and `/zfast-ship` (Approved→Released, refuses non-zero tests and high risk). Twelve steps collapse to two; the trace still shows every state; the safety gate stays.

`/znext` is flow-aware: it skips your flow's n/a stages and stops at its terminal.

---

## Part 8 — The board: from idea to a 6-column pipeline

Zaude's PM layer is **Intake-first** and, like everything else, a projection of the trace.

### 8.1 The local loop

```text
> /zintake                        # drop a rough idea  -> ZI-007
> /zboard                         # Intake + Backlog, in the terminal
> /zpromote --intake ZI-007 --title "…" --story "As a …" --ac "…"
                                  # idea -> Feature ZA-2026-00042 (+ child tasks/bugs)
> /zitem-activate --id ZA-2026-00042
                                  # the item gets its OWN signed sub-trace: .zaude/items/ZA-2026-00042/
> /zactive-set --id ZA-2026-00042 # focus: lifecycle commands now record into that item
```

Every promoted item runs the same 14-state machine in its own sub-trace, so five features in flight means five independent, individually-verifiable traces — not one tangled log. `/zactive-set --clear` returns to the root.

For autonomous multi-item work: `/zboard-next` prints the next board-level action (promote / activate / focus + drive), and `/zboard-dod` is the loop's end condition — **intake empty AND every promoted item done-with-evidence**.

### 8.2 The GitHub pipeline

With a PAT in `~/.zaude/secrets/github-pat`:

```text
> /zpm-init --login you --repo your-repo    # provision GitHub Projects v2 (or let pm-sync do it)
> /zpm-sync                                 # push the board — idempotent
```

The 14 states collapse onto **6 pipeline columns** — this mapping is the kernel's, verbatim:

| Column | Which lifecycle states land here |
|---|---|
| **Intake** | Intake |
| **Backlog** | Clarified, Prioritized, Planned, Designed, RiskClassified, Approved |
| **In Progress** | Implemented |
| **In Review** | Tested, Reviewed |
| **Ready for Release** | Verified, Shippable |
| **Shipped** | Released, Closed |

`pm-sync` self-heals the board's Status field to these columns on every run and advances each card from its item's **sub-trace state** — the board follows the real work, not someone's drag-and-drop optimism. A parent story sits in the least-advanced column of its children. `/zpm-pull` reconciles GitHub-side edits (business fields: PM wins; lifecycle: trace wins). `/zpm-mirror` writes `vault/<slug>/backlog.md` for offline reading.

---

## Part 9 — The review panel

Self-review is the quiet failure mode of AI coding: the same weights that wrote the bug approve it. Zaude's answer is **model diversity** — up to five independent seats:

| Seat | Model family | Authenticate |
|---|---|---|
| Claude lenses | your session model (code-reviewer, architect-review, security-auditor) | built in |
| Codex | GPT (5.x) | `codex login` |
| OpenCode | provider-agnostic (Gemini / GPT / local) | `opencode auth login` |
| Kimi | Moonshot `kimi-for-coding` | `kimi login` |
| GLM | Zhipu / z.ai | key → `~/.zaude/secrets/zai` |

The contract, exactly as the kernel enforces it:

- **Seats are best-effort and never gate.** A seat that's not installed, not logged in, or out of credit is recorded and skipped — a vendor outage can't wedge your release. The ship gate reads one number: `unresolved_critical_high` in the review ledger.
- **But silence is not consent.** On **T3/T4**, a **clean** review (`--unresolved 0`) is **refused** if an available seat didn't run and wasn't explicitly acknowledged (`--skip-<seat>-ack "reason"`). You can be honest about skipping; you can't skip invisibly.
- **Findings are severity-ranked** (CRITICAL/HIGH/MEDIUM/LOW), and the lead (Claude) synthesizes the verdicts — adversarially. A finding all five seats agree on is still checked against the code before it's believed.

Seat status any time: `/zcodex`, `/zopencode`, `/zkimi`, `/zglm` — read-only, always exit 0. Each reports availability and retry window; codex and glm also report token state (opencode and kimi have no token concept).

> **Why bother with five models?** Because it demonstrably works: model-diverse seats routinely catch HIGH-severity issues the lead model missed in its own code. One seat is a sanity check; five seats with different training are a review.

---

## Part 10 — Memory, persona & session continuity

### 10.1 Collective memory

```text
> /zremember "PG connection pool must stay ≤ 20 on the shared box — outage 2026-05-12" --tags infra,limits
> /zrecall "connection pool limits"
```

Append-only lessons, TF-IDF retrieval, **secret-redacted in the kernel** before anything persists, stored operator-private under `.zaude/memory/` (gitignored, never pushed).

### 10.2 The persona — decide as the operator would

`/zpersona` maintains a compact profile that autonomous mode loads **first**, so "what would the operator do here" is answered from recorded data, not guessed. Its management model is deliberately conservative:

- Cheap **signals** stream in (corrections, acceptances, stated rules); beliefs start **tentative**.
- A belief is **confirmed** — and only then enters the always-loaded brief — after repeated reinforcement. Repetition is how a real preference proves itself.
- Confidence **decays** with recency (floored, so reinforced beliefs never vanish); similar-but-different statements are flagged as **drift** for the operator to resolve, never silently merged.
- It is **advisory only**: it never overrides an explicit instruction or a safety gate.

### 10.3 wrap / start — the lossless session ritual

The trace records lifecycle **state**; it cannot see the conversation. That gap is where sessions used to die. The v3 ritual closes it:

**`/zwrap`** (end of every session): final report-only review → `vault-sync` (trace → vault) → a **mandatory session log** at `vault/<slug>/sessions/YYYY-MM-DD.md` with ten sections — TL;DR, what happened **with evidence anchors** (commands, exit codes, hashes, run ids), in-flight work, leftovers, a **next-session runbook**, working-tree inventory, board delta, artifacts verified on disk, ready-to-paste decision drafts, credentials exposed — under a `none`-honesty rule (empty sections say `none`; omitting one is a violation) → lessons to collective memory → best-effort `vault-push`.

**`/zstart`** (start of every session): state + board + **reads the newest session log back** — and re-checks each in-flight item's real status *now*, because background work may have finished or died while you were away. If the vault is staler than the latest real work, it warns loudly instead of trusting it.

The bar both are held to: **a zero-context agent must be able to resume the project from the vault alone.**

(`/zstatus` remains the terse one-liner; `/zstart` is the rich resume. `/znew` opens a fresh, resumable session in the same project when you want a clean context without losing the old one.)

---

## Part 11 — The autonomous loop & the operator's playbook

Everything above works interactively. Zaude's real shape appears when you stop driving every step: `/zbuild` runs the **autonomous engine** — plan → design → implement → review panel → verify — recorded in the signed trace and driven to **tier-4: done-with-evidence**. `/zdod` (per item) and `/zboard-dod` (whole board) are the stop conditions: terminal state reached **with** applicable evidence, intake empty. The loop stops on proof, not on "looks healthy."

> **Naming heads-up:** "tier-4" here is the **autonomy bar for doneness** (level 4 = done *with evidence*). It is unrelated to **risk tier T4** from Part 6.1 — an unfortunate collision worth internalizing once: risk tiers gate *how carefully* work proceeds; tier-4 doneness gates *when it may stop*.

A whole-board autonomous run looks like this:

```text
> take the board and drive it

[Zaude route] intent=/build  mode=propose  confidence=0.81

/zboard-next            -> "activate ZA-2026-00007, then drive it"
/zitem-activate --id ZA-2026-00007
/zactive-set  --id ZA-2026-00007      # lifecycle now records into this item's sub-trace
/zbuild                               # plan -> design -> implement -> panel -> verify, to tier-4
/zdod                   -> done-with-evidence ✓
/zboard-next            -> next item … (repeat)
/zboard-dod             -> MET: intake empty, every item done-with-evidence — the loop ends
```

A `confirm`-mode step (anything destructive) surfaces mid-run and waits for you; everything else keeps moving.

This section is the part that makes you use Zaude *like its author*. These are the standing rules the system was shaped around — adopt them and the tooling clicks into place:

**1. Done means done-with-evidence — tier-4, nothing less.**
A real exit code from a real run. A review at 0 CRITICAL / 0 HIGH with the panel actually run. Live verification of the actual behavior — drive the app, don't just read the diff. "It compiles" and "the agent said so" are not states in the machine, and they shouldn't be states in your head.

**2. Never claim without proof.**
"Fixed", "deployed", "merged" — only with the receipt in hand (the git log, the pipeline run, the live check). An unverified success claim is worse than a failure report: it poisons the trace your future sessions trust.

**3. Never go stale.**
In an autonomous run you are always either **actively working** or **explicitly waiting on a named thing** (a build, a panel seat, a deploy). "Waiting" with nothing named is stalling. If nothing blocks you, pick the next-highest-value item from the board and drive it — mechanically: `/zboard-next` names the item, `/zbuild` drives it, `/zdod` says when it's truly done. Only the operator's explicit stop ends a loop.

**4. Decide, don't ask — but announce the dangerous parts.**
Consult the persona → recorded decisions → project docs, then make the call and keep moving; re-asking approval for every step is how autonomy dies. Mechanically: `/zpersona` prints the confirmed-beliefs brief, past decisions live in `vault/<slug>/decisions.md`, and `/zrecall <topic>` searches the lesson memory. The exception is destructive actions: announce **what / risk / rollback**, give the operator a beat to object, then proceed. `confirm`-mode routing enforces the same instinct structurally.

**5. The board mirrors reality, always.**
Every discovered issue becomes a card **before** you work on it (dup-check first). Cards move when the state moves — `pm-sync` does this from the trace, so the cheapest way to keep the board honest is to keep the trace honest. Nothing is "Shipped" without merge evidence.

**6. Refusals are navigation.**
When a command refuses, it names what's missing — the required state or the absent artifact — and `/znext` names the next legal command. Follow them. The gates encode the process you'd want a careful colleague to hold you to at 2 a.m. — bypassing them with `/zwaive` is legal but *logged*, and it should be as rare as it sounds.

**7. Scale the ceremony to the work.**
A typo fix does not need a 12-state pilgrimage — that's what `/zfast` is for. A schema migration does not get the fast lane — that's why `/zfast` refuses T3/T4. Choosing the right weight is not cheating; it's the design.

**8. Wrap every session. No exceptions.**
The five minutes of `/zwrap` is the difference between compounding context and starting from amnesia tomorrow. If you remember one habit from this guide, make it this one.

---

## Part 11b — The field workflow: running many agents on one product

Opt-in. It is the operating contract for a main session that directs many sub-agents on a live product. The full text is [docs/19](./docs/19-field-workflow.md); the short version:

1. **AI leads.** A fix only REMOVES a rule or gives the AI a SERVER FACT (what the system really returned), and it covers the whole class of requests, never one case. No new holds, classifiers, answer templates, caps or "safe default" restrictions. One design owner per class. Two fix rounds on the same defect class, then redesign.
2. **Cost.** One builder at a time, lean briefs that quote what matters, hand over before the context gets large, no model-driven polling (`tools/loop/cheap_watch.py` is a plain script).
3. **Evidence.** "Done" means deployed and proven at the exact sha, with a before/after and a positive control, recorded in a ledger (`templates/loop/TIER4_LEDGER.md`).
4. **Merges.** Every check proven on the exact head; an independent audit file (`templates/loop/AUDIT_TEMPLATE.md`) before a protected-branch push.
5. **Working method.** One cursor file, one open-streams register (`tools/loop/reg_update.py`, `tools/loop/stale_streams.py`), and a keep-working tick (`templates/loop/KEEP_WORKING_TICK.md`).

The hooks that enforce it ship with the workflow layer and are off until configured in `~/.zaude/config.json` (except `no-compound-cd.py` and `no-scratchpad-glob-rm.py`, which are on):

| Hook (PreToolUse) | Refuses |
|---|---|
| `agent-brief-guard.py` | an in-scope agent brief without the AI-leads block; a builder brief without the `CLASS:` line |
| `audit-gate.py` | a push to a protected branch without a `VERDICT: 0 NARROW` audit of the exact sha |
| `expensive-run-needs-ok.py` | a configured expensive run without the main session's OK token |
| `noisy-output-must-be-filtered.py` | an unfiltered read of a configured noisy command |
| `no-offlimits-host.py` | a network command aimed at a configured off-limits host |
| `no-compound-cd.py` | `cd <dir> && ...` (it stalls unattended runs on an approval prompt) |
| `no-scratchpad-glob-rm.py` | wildcard deletes in the shared scratchpad |

---

## Part 12 — Safety model & honest limits

Zaude is explicit about what it defends against and what it doesn't:

- **Defended:** accidental out-of-order shipping (state machine), silent skipping of review seats (panel completeness), hand-edited/forged history (hash chain + HMAC, fail-closed), hand-edited projections (vault gate), premature deploys (release token tripwire), risky edits before design (T3/T4 gate).
- **Deliberately not defended:** the **operator**. Deleting `.zaude/`, setting `ZAUDE_DISABLE=1`, editing the hook config — these are seatbelt-releases, not attacks. Zaude assumes you own your machine.
- **Known honest limit:** an agent with unrestricted same-user Bash could read the HMAC key (`~/.zaude/keys/`) — the trace is integrity **evidence**, not a cryptographic boundary against a malicious local process. The `deploy-needs-release-token` gate is a regex tripwire, not a wall; the real wall is the state machine's refusal to mint a token without evidence.
- **Fail direction is chosen per surface:** before a project is resolved, the gate hook fails **open** (a broken hook install or kill-switch check must never brick sessions in unrelated directories). But once a project is onboarded, safety wins: a **present-but-corrupt project marker denies in any mode** (the mode lives inside the file that can't be read), a gate-evaluation error in `enforce` **denies** with a pointer to `ZAUDE_DISABLE=1`, and the kernel fails **closed** on trace forgery. Corrupt history and corrupt config never silently pass.
- **Everything is reversible:** `install` snapshots to `~/.zaude/restore-points/` before touching `~/.claude`; `uninstall` is manifest-driven; the kill switches work instantly.

One trap worth naming: **`policy.json` is not the law.** It drives the *generated surface* (slash commands, agents, hook block). The lifecycle, gates, and risk tiers are **hardcoded in the kernel** — editing `policy.json` cannot loosen them.

---

## Part 13 — Command reference

Slash commands are the `z`-prefixed generated surface; each wraps `python "$HOME/.zaude/bin/zaude.py" <cmd>`. A few maintenance commands are CLI-only.

**Lifecycle:** `/zintake` `/zclarify` `/zprioritize` `/zplan` `/zdesign` `/zclassify-risk` `/zapprove` `/zimplement` `/ztest` `/zreview` `/zverify` `/zshippable` `/zship` `/zclose` — plus `/zstatus`, `/znext`, `/zdod`, `/zwaive`.

**Flows & fast lane:** `/zflow`, `/zflow-finish`, `/zfast`, `/zfast-ship`, `/zbuild` (the autonomous engine).

**Board & PM:** `/zboard`, `/zintake`, `/zpromote`, `/zitem-activate`, `/zactive-set`, `/zboard-next`, `/zboard-dod`, `/zpm-init`, `/zpm-sync`, `/zpm-pull`, `/zpm-mirror`.

**Sessions & memory:** `/zstart`, `/zwrap`, `/znew`, `/zremember`, `/zrecall`, `/zpersona`.

**Vault:** `/zvault-sync`, `/zvault-push`.

**Review seats:** `/zreview` (the gate), `/zcodex`, `/zopencode`, `/zkimi`, `/zglm` (status, read-only).

**Health & integrity:** `/zdoctor`, `/zrepair`, `/ztrace-verify`, `/zagents`, `/zroute` (see what the router would do).

**Project setup:** `/zonboard` (full scaffold), `/zrunner` (CI workflow / self-hosted runner).

**CLI-only** (run as `python ~/.zaude/bin/zaude.py <cmd>`): `init` (minimal, no vault/git), `gen`, `gen-status`, `install`, `uninstall`, `update`, `package`, `version`, `pm-move`, `scan-markers`.

**Workflow layer** (installed by `install/install.*`, not `z`-prefixed): `/start`, `/build`, `/review`, `/ship`, `/wrap`, `/decision-map`, `/e2e-test`, `/microscope` and `/zaude-push`. See [docs/05](./docs/05-commands.md).

---

## Part 14 — Troubleshooting & FAQ

**A command refused. Is something broken?**
No — that's the kernel doing its job. A refusal names the state it requires or the artifact it's missing. `/znext` tells you the next legal command; `/zstatus` shows the raw state.

**"not an onboarded Zaude project"** — the kernel ignores directories without a `.zaude/project.json` marker. Run `/zonboard` (or `zaude init` for the minimal variant).

**"board is STALE — N change(s) since the last /pm-sync"** — local trace rows haven't been pushed to GitHub. Run `/zpm-sync`. (First sync needs `--login` and `--repo`, or a prior `/zpm-init`.)

**A review seat "failed".** Seats never gate — check `/zcodex` / `/zopencode` / `/zkimi` / `/zglm` for availability and auth. On T3/T4 clean reviews, either run the seat or record `--skip-<seat>-ack "reason"`.

**`state.json` looks wrong / was deleted.** `/zrepair` rebuilds it from the trace. The trace is never rewritten.

**I suspect the trace itself.** `/ztrace-verify` — validates the hash chain, the HMAC, and a full legal replay, for the root and every item sub-trace.

**`current-state.md` says something stale.** Never edit it — run `/zvault-sync` (or the full `/zwrap`). If a freshness warning appears at session start, read the newest `sessions/*.md` before trusting any status claim.

**How do I turn Zaude off right now?** Create `~/.zaude/disabled` — bash: `touch ~/.zaude/disabled`; PowerShell: `New-Item -ItemType File $HOME\.zaude\disabled` — or set `ZAUDE_DISABLE=1`. Delete the file to re-enable. Instant, reversible, no uninstall.

**Does Zaude send my code anywhere?** No. Stdlib-only local kernel, no API calls, no telemetry. The only network egress is what *you* configure: GitHub sync (your PAT) and the review-seat CLIs you log into.

**Where does everything live?**

| Path | What |
|---|---|
| `~/.zaude/` | kernel, policy, generated surface, secrets, HMAC keys, restore points, kill switch |
| `<project>/.zaude/` | marker, signed trace, artifacts, item sub-traces, persona, memory, PM config |
| `<project>/vault/<slug>/` | human-readable projection: current-state, decisions, sessions, backlog |
| `~/.claude/` | your normal Claude Code config — Zaude adds z-prefixed commands, three capability agents (`evidence-verifier`, `supply-chain-auditor`, `ui-design-implementer` — unprefixed), and a hook block |

---

## What's next

| Go deeper on | Read |
|---|---|
| The kernel & lifecycle internals | [docs/15-kernel.md](./docs/15-kernel.md) |
| Routing, persona & memory design | [docs/16-operator-learning-layer.md](./docs/16-operator-learning-layer.md) |
| The agent ecosystem | [docs/17-agent-ecosystem.md](./docs/17-agent-ecosystem.md) |
| What the gates honestly defend | [docs/18-threat-model.md](./docs/18-threat-model.md) |
| Field workflow (AI leads, cost, evidence, loop tools) | [docs/19-field-workflow.md](./docs/19-field-workflow.md) |
| Where to run it: a reference Proxmox build (Claude CT, Hermes, OpenBao, GitLab) | [docs/20-reference-infrastructure.md](./docs/20-reference-infrastructure.md) |
| Every chapter (install, vault, hooks, workflow commands, agents, troubleshooting) | [docs/README.md](./docs/README.md) |

*Don't vibe code. Zaude code.*
