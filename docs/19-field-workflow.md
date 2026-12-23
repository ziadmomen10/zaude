# 19 — Field workflow: running an AI-led product with autonomous agents

This chapter is the operating contract distilled from running Zaude day and night on a real,
customer-facing AI product with a main session ("MAIN") directing many sub-agents. It is opt-in:
copy the parts you want into your project `CLAUDE.md` (a condensed block ships in
`templates/claude-config/CLAUDE.md`), enable the hooks in `~/.zaude/config.json`, and copy the loop
tools from `tools/loop/` into your project.

Every rule below exists because its absence cost real time or money. The reasoning is kept so you can
judge when a rule applies; the incidents are not.

---

## 1. AI leads; no hand-written rules (the top rule)

When the product is an AI that plans, acts and answers, the AI should do so from **what the system
returned**, not from rules the team wrote around it.

### Why teams go in circles

The loop looks like: detect, patch, detect, patch. Its causes:

1. **Every risk gets a new hand-written rule.** Each rule fits one observed case, so every new situation
   needs another rule.
2. **Rules collide.** Two fixes that each pass their own tests break each other; a lock meant for writes
   blocks a read-only check.
3. **Code builds the answers from templates**, so the AI's real findings are dropped.
4. **One narrow fixer per symptom.** Each closes the ticket in front of it, and nobody owns the design.
5. **A reviewer objects twice, the team retreats to a "safe default":** more restriction, more blocked
   requests.
6. **No finish line:** the target keeps moving, and every new test finds new failures.

### The agreed way

- **A fix only has two allowed shapes: REMOVE the rule that caused the failure, or give the AI a SERVER
  FACT** (state the system itself wrote or verified: a dispatch record, a package-manager result, a
  health check; never text a model produced).
- **Never add** a hold, refusal, block, regex/keyword classifier, canned or code-built message, answer
  template, per-case cap, command/phrase list, or "safe default" restriction to the product.
- **No case-by-case fixes.** A fix covers its whole **class** (every request of that kind), never one row,
  stack, phrasing or test case. If a fix seems to need a new rule, STOP and report it to MAIN instead of
  building it.
- **A small fixed keep-list stays**, and only it: for example the user's explicit approval click and Stop,
  backup + validation + restore around changes, secrets kept out of chat, billing/metering, the execution
  gate, off-limits targets, and proven read-only observation. Keep yours short and written down.
- **One design owner** per class decides the design. Builders execute it; they do not each invent their own.
- **Two rounds, then redesign.** If the same defect class reopens after two fix rounds, stop patching: the
  design owner removes the rule or gives the AI a server fact. Never invert to a more restrictive default.
  On keep-list safety paths, fail closed and report to MAIN.
- **A fixed target.** Agree the scenario set (test cases + end-user journeys) up front. Every scenario passes
  on the test environment before anything is promoted.
- **Answers** come from the AI: the first line answers the user's exact question; organized markdown; a
  handover for anything created (links, how to use, next steps). Style guidance goes in the prompt, never
  a template.
- **Safety from facts, not text.** A trust decision never parses model-written shell or prose. Use records
  the server wrote and state a daemon or package manager verified.

### Enforced by hooks, not memory

A rule that lives only in a rules file drifts under load. Three mechanisms keep it:

| Mechanism | What it enforces |
|---|---|
| `agent-brief-guard.py` (PreToolUse Agent/Task) | A brief in scope must carry the AI-leads block (`REMOVE`, `SERVER FACT`, `narrow`). A builder brief (one that pushes) must also require the final line `CLASS: <name>; members: <list>; rule removed: <what>; server facts given: <what>`. |
| `audit-gate.py` (PreToolUse Bash/PowerShell) | A push to a protected branch needs an `AUDIT_*.md` with `AUDITED HEAD: <exact sha>` + `VERDICT: 0 NARROW`, from an independent auditor given only the rule and the diff (`templates/loop/AUDIT_TEMPLATE.md`). MAIN never rules a narrow flag away itself. |
| The keep-working tick, step 0 | Every tick re-checks that running fixers follow the agreed way (`templates/loop/KEEP_WORKING_TICK.md`). |

A CI guard ("no new holds") that fails when a new refusal/hold/code-built message appears outside the
keep-list is the natural fourth layer; it is product-specific, so Zaude documents it but does not ship it.

---

## 2. Cost

Measured on long autonomous runs: almost all spend was **agents re-reading their own context** (cache
reads outnumbered output tokens by three orders of magnitude), and most calls ran above the long-context
price threshold. So:

- **One builder at a time** (two only with the operator's word).
- **Hand over early.** An agent hands over at a fixed context size (pick one well below the long-context
  premium threshold), with its job list. A stream whose owner ends gets a successor or a recorded cancel
  in the same MAIN turn.
- **Lean briefs.** Every brief carries: the item, its fence (what not to touch), acceptance criteria, exact
  files, exact commands. The agent reads only what the brief names. Never "read the handover file"; the
  brief quotes the lines that matter (≤ 20).
- **No model-driven polling.** A plain script (`tools/loop/cheap_watch.py`) checks CI, PR heads, health and
  verdicts, and MAIN is woken only on a change it prints. Restart MAIN (`/clear` + resume) at checkpoints.
- **Filter tool output at the source.** Output goes through `head`/`grep`/`--jq` (≤ 40 lines). Never cat a
  log; never read a large file without a line range. `noisy-output-must-be-filtered.py` enforces it for the
  commands you list.
- **Review seats: external first.** Model-diverse CLI seats review first; a Claude security seat runs only on
  security-critical changes and reviews a delta patch, never a whole worktree. At most one per round.
- **Budget meter.** A local token estimate under-counts; the real figure comes from your provider's billing.
  Stop at the cap the operator sets; never invent a margin.

---

## 3. Quality gates (tier-4 = done with evidence)

1. **Build exit 0 with the real code captured**; quote the guard's own count line, never an exit-code echo.
2. **Review panel: 0 critical / 0 high on the final head.** Medium/low go to cards unless they touch
   security, data loss, money or something users see (then they are fixed in the same change). Validate
   every finding against the real diff first.
3. **Live end-user verification** on the test environment (browser automation as a real user, the real
   sign-in path), with before/after evidence and a **positive control** that the NEW code path ran.
   Backend proof alone is never enough.
4. **Deploy proven inside the running service** (a marker, a start time after the deploy); rollback recorded
   and tested first.
5. **Every new or changed HTTP route is in the API spec in the same change**; a spec-drift guard enforces it.
6. **Systemic fixes only:** a fix survives a rebuild of the environment and carries its guard. No manual
   one-off as a closing state.
7. **Two independent layers** (code / runtime / data / user). A negative claim needs evidence too.

Every shipped change gets a row in the evidence ledger (`templates/loop/TIER4_LEDGER.md`). No ledger PASS =
"built", never "fixed" or "done". Proof scales with risk: high-risk paths (auth, execution gate, credentials,
money, safety scanners, firewall) get every non-mutation guard + the mutation tests the diff selects + a
security seat; low-risk changes (copy, docs, flagged config) get their own guards + one review seat.

---

## 4. CI and merges

### Test process: head-only, stored baseline

- Before every push: a gate green on the **exact head**, compared with the **stored result of the base sha**.
  Never re-run a base sha that already has a stored result.
- Small/normal change: the guards the diff selects + their mutation tests. Release heads, deploy builds and
  safety-chokepoint changes: ALL non-mutation guards + the mutation tests the diff selects.
- After a fix: re-gate only the red rows + the rows the fix selects; every other row is **carried** with its
  job id and sha. Unselected mutation tests run in a nightly full run, never per release.
- A deferred mutation test is never counted green; a re-run row with no result is a FAIL.

### Speed rules

1. **Seat first, gate second.** A review seat + a local smoke run of the changed guards BEFORE any shared
   test-host gate. Never launch a host gate on a head no seat has seen.
2. **One full suite per RELEASE head.** Intermediate heads get targeted rows only. A full-suite launch needs
   MAIN's OK, and MAIN first checks it can serve as the release run (`expensive-run-needs-ok.py`).
3. **Host hygiene every tick** (`tools/loop/host_hygiene.py`). A job on a superseded head, a parked stream, or
   a dead launcher with no successor is cancelled the same tick (announced, by exact id). OVERLOAD (load
   above ~1.3 × cores) = launch nothing new on that host. A head change cancels the old head's queued jobs in
   the same step.
4. **Agent context:** briefs quote ≤ 20 lines; command output goes through head/grep; hand over with the job
   list.

### Merge bar

Every row proven for the exact head: it ran on that head, or it is carried from a head that differs only in
files the row does not select (job id + sha printed). No row green on base is red on head. Hosted CI green on
the exact head. Then seats recorded, fence check, clean merge-tree, merge with a head-sha match. Only one
merge captain merges. Never push red, never stream work-in-progress pushes to an open PR, fix a red in the
same work step. Commit only your own paths (`git commit -o <paths>`) when the workspace index is shared.

---

## 5. Working method

- **A single cursor.** One `NOW.md` file says where the run is. Read it first; rewrite (never append) it at
  every state change.
- **Follow up on everything.** Every status reply ends with one short table of ALL open streams from the
  stream register (state, next step, waiting on). A stream that finishes, fails, is parked, blocked or handed
  over is reported in the same turn with the reason. Nothing leaves the table without a line saying how it
  ended. Update the register first, then report from it.
- **Stale check.** `tools/loop/stale_streams.py` flags every in-scope stream nobody moved for N hours, and a
  register nobody updated. Each STALE line is acted on in the same tick. `tools/loop/reg_update.py` updates a
  row atomically and refuses to shrink the register.
- **Highest user value first**, in dependency order.
- **No sleep/poll loops.** Start a job once, end the turn, read it on wake. Kill only by exact pid.
- **Never edit a shared tool in place** while others may run it: private copy, then an atomic landing.
- **Operator words** have fixed meanings (e.g. "pause" = halt with no report; "stop the loop" = groom +
  checkpoint + report; "never do this again" = codify it as a hook, a guard or a memory lesson).
- **Lessons** go to memory as one fact per file plus an index (`templates/loop/MEMORY_LESSON.md`).

---

## 6. What ships

### Hooks (`templates/claude-config/hooks/`, installed to `~/.claude/hooks/`)

| Hook | Event / matcher | Config key (`~/.zaude/config.json`) | Default |
|---|---|---|---|
| `agent-brief-guard.py` | PreToolUse `Agent\|Task` | `agent_brief_guard` | off until `enabled: true` |
| `audit-gate.py` | PreToolUse `Bash\|PowerShell` | `audit_gate.branches`, `audit_gate.audit_glob` | off until branches set |
| `expensive-run-needs-ok.py` | PreToolUse `Bash\|PowerShell` | `expensive_runs` | off until set |
| `noisy-output-must-be-filtered.py` | PreToolUse `Bash\|PowerShell` | `noisy_commands` | off until set |
| `no-offlimits-host.py` | PreToolUse `Bash\|PowerShell` | `offlimits_hosts`, `offlimits_exempt_cwds` | off until set |
| `no-compound-cd.py` | PreToolUse `Bash\|PowerShell` | `no_compound_cd` | on |
| `no-scratchpad-glob-rm.py` | PreToolUse `Bash\|PowerShell` | `scratchpad_marker` | on |

All fail open on missing or invalid config, except `audit-gate.py`, which fails closed when a gated push's
sha cannot be resolved.

### Loop tools (`tools/loop/`, copy into your project)

| Tool | Purpose |
|---|---|
| `stale_streams.py` | Flags stale streams and a stale register (`STREAMS_REGISTER.example.tsv` shows the format). |
| `reg_update.py` | Atomic register row upsert; refuses to shrink the register. |
| `cheap_watch.py` | No-model watchdog: config-driven read-only probes, WAKE only on change, debounced (`watch.sample.json`). |
| `host_hygiene.py` | Load + job list per shared test host; flags OVERLOAD / OLD / PARKED_STREAM. Read-only. |
| `console_reaper.ps1` | Windows: kills orphaned console hosts, warns on low memory. |

### Templates (`templates/loop/`)

`KEEP_WORKING_TICK.md` (the tick prompt), `AUDIT_TEMPLATE.md` (independent audit), `TIER4_LEDGER.md`
(evidence ledger), `MEMORY_LESSON.md` (lesson + index format).
