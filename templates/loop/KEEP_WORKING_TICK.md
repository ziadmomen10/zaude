# KEEP-WORKING TICK (template)

A session-scheduled prompt (e.g. a cron such as `4,14,24,34,44,54 * * * *`) that keeps an autonomous
run moving until the work is actually done. Scheduled prompts are usually session-only and die with
the session: recreate the tick, word for word, at the start of every main session. Adapt the
`<placeholders>`; keep the order of the steps.

Cost rule: the tick itself runs only plain scripts (no model-driven polling). A step that needs a
model is done by the main session only when a script printed something to act on.

---
KEEP-WORKING TICK. Terse.

0) AGREED-WAY CHECK FIRST.
   a) Every running fixer either REMOVES a rule or gives the AI a SERVER FACT, covers its whole CLASS
      (the class plus 2+ other members), and executes the ONE design owner's design
      (`<design doc path>`). Stop or redirect any fixer that refines or replaces a rule, or patches one row.
   b) No fixer past round 2 on the same class without a redesign by the design owner.
   c) Nothing reaches the protected branch without an independent `AUDIT_*.md` at `VERDICT: 0 NARROW`
      for the exact head (hook-enforced; never bypass it, never rule a narrow flag away yourself).
   d) The target is fixed: `<the fixed scenario set>`; every scenario passes on the test environment
      before anything is promoted.
   The hooks `agent-brief-guard.py` and `audit-gate.py` must be registered in `~/.claude/settings.json`;
   if missing, restore them first.

0b) STALE CHECK: run `python tools/loop/stale_streams.py --hours 8`. For EVERY STALE line, in THIS tick
    either launch/resume an agent on that stream or move it yourself, then update its register row
    (`tools/loop/reg_update.py <id> <state> <next step>`). A stream that truly cannot move gets its reason
    in the row and in the next report. "REGISTER NOT UPDATED" = update the register from real evidence
    first. Every new stream, finding or request gets a row the moment it appears. Never mark a row moved
    without real movement (a commit, a result or verdict file, a deploy).

1) AGENTS: count only agents that are actually running. An agent "waiting on background work" is not
   working. If fewer than `<N>` are running, launch or resume agents on real open work in THIS tick, in
   this order: a) anything ready but not yet deployed to the test environment; b) results ready to read:
   read them, then push/fold; c) failing scenarios: root-cause and fix the CLASS (remove a rule or give
   a server fact); d) open items from the work log; e) new end-user journeys on the test environment to
   find new failures.

2) HANDOVER: an agent past `<context limit>` tokens or `<call limit>` calls with work left hands over to a
   fresh one with a lean brief (the AI-leads block, exact files, exact commands, budget).

3) HEALTH: probe the environments you depend on (`python tools/loop/cheap_watch.py`). A target that is
   down = notify the operator and keep working where you can. Never switch targets on a flapping link.

3b) WORKSTATION MEMORY (Windows): `powershell -NoProfile -File tools/loop/console_reaper.ps1 -Kill`.
    WARN=LOW_MEMORY = launch no new agent or local build this tick; tell agents to cut background shells.

3c) TEST-HOST HYGIENE: `python tools/loop/host_hygiene.py`. Cancel (announced, by exact id) every job
    on a superseded head, a parked stream, or a dead launcher with no successor. OVERLOAD host = no new
    launches there. Every job on a shared host has a named owner in the register.

4) PROMOTION: only a train proven on the test environment is promoted, through the written runbook,
   with the operator's explicit words on record.

5) DONE means: every evidence-ledger row PASS on the deployed sha, every item closed or ruled, and the
   operator-only items listed. Never call it done before that; say honestly what is left.

Safety unchanged: never touch off-limits hosts, never open secret stores, never print secrets,
production only via the runbook.
---
