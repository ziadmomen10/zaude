"""
cli.py (v0.2.0) — the deterministic worker behind the slash commands. Commands COMMIT
transitions (agents only draft). Each transition needs its required artifact; /review, /verify
and /ship enforce the quality chain; /waive is the ONLY way to bypass a gate (and it is logged).
"""
import os
import sys
import json
import time
import argparse
import tempfile
import subprocess

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import (paths, trace, state as st, pm, onboard, gates, codex, agents,  # noqa: E402
                 persona, router, memory, vault, opencode, kimi, glm)


def _kernel_version():
    try:
        with open(os.path.join(os.path.expanduser("~"), ".zaude", "kernel", "CURRENT"),
                  "r", encoding="utf-8") as f:
            return f.read().strip()
    except Exception:
        return None


def _zaude_dir(root):
    return os.path.join(root, ".zaude")


def _project_kernel_version(zaude_dir):
    try:
        with open(os.path.join(zaude_dir, "project.json"), "r", encoding="utf-8") as f:
            return json.load(f).get("kernel_version")
    except Exception:
        return None


def _projection_out(zaude_dir, root):
    p = st.reduce(trace.read_trace(zaude_dir, root, verify=True))
    return {
        "current_state": p["current_state"],
        "allowed_next_states": st.next_states(p["current_state"]),
        "kernel_version": _project_kernel_version(zaude_dir),
        "risk_tier": p["risk_tier"],
        "artifacts": p["artifacts"],
        "waived_gates": sorted(p["waived_gates"]),
        "release_token_active": p["release_token_active"],
        "last_transition": p["last_transition"],
    }


def _refresh_state(zaude_dir, root):
    trace.write_state(zaude_dir, _projection_out(zaude_dir, root))


def _write_artifact(zaude_dir, name, obj):
    trace.write_json_atomic(os.path.join(zaude_dir, "artifacts", name), obj)


def _read_artifact(zaude_dir, name):
    try:
        with open(os.path.join(zaude_dir, "artifacts", name), "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _commit(zaude_dir, root, frm, to, command, artifact_name=None, artifact_obj=None,
            extra_rows=None):
    lp = trace.acquire_lock(zaude_dir)
    committed = False
    try:
        cur = st.reduce(trace.read_trace(zaude_dir, root, verify=True))["current_state"]
        if cur != frm:
            sys.stderr.write("refused: %s requires state=%s but state=%s\n" % (command, frm, cur))
            return 3
        if not st.can_transition(frm, to):
            sys.stderr.write("refused: illegal transition %s -> %s\n" % (frm, to))
            return 3
        if artifact_name is not None:
            _write_artifact(zaude_dir, artifact_name, artifact_obj)
        for r in (extra_rows or []):
            trace.append_row(zaude_dir, r, root)
        trace.append_row(zaude_dir, {"kind": "transition", "from": frm, "to": to,
                                     "command": command, "artifact": artifact_name}, root)
        committed = True
        try:
            _refresh_state(zaude_dir, root)
        except Exception as e:
            sys.stderr.write("note: committed; projection refresh failed (%s); `zaude repair`.\n" % e)
    finally:
        trace.release_lock(lp)
    if committed:
        print("OK: %s  %s -> %s" % (command, frm, to))
        return 0
    return 1


# ---------------------------------------------------------------- resolve
def _resolve(args):
    proj = paths.find_project(args.path or os.getcwd())
    if proj is None:
        sys.stderr.write("not an onboarded Zaude project\n")
        sys.exit(4)
    return proj["zaude_dir"], proj["root"]


def _resolve_active(args):
    """LIFECYCLE/FLOW resolve (P4): like _resolve, but returns the ACTIVE work item's single-track
    sub-trace dir when one is set, so a lifecycle command (clarify..close, fast, flow, next, dod,
    status, repair, vault-sync) records into the active item's OWN trace. An explicit `--item <id>`
    overrides the active pointer (and is created/required to exist). With no items/ dir and no active
    item, returns `.zaude` — BYTE-IDENTICAL to today (the legacy single-track path). The ROOT is
    returned UNCHANGED (the shared key + protect_zaude both key off the root). Returns (dir, root).

    PM/BOARD/onboard commands keep using _resolve (the ROOT) — they manage the board itself, not an
    item's lifecycle."""
    from lib import board
    zd, root = _resolve(args)
    override = getattr(args, "item", None)
    if override:
        if not board._valid_item_id(override):
            sys.stderr.write("refused: invalid --item id %r\n" % override)
            sys.exit(3)
        d = board.item_dir(zd, override)
        if d is None:
            sys.stderr.write("refused: invalid --item id %r\n" % override)
            sys.exit(3)
        # SELECTION must be bound to a committed marker: a dir alone (crash orphan / planted sub-trace)
        # is NOT a valid target — require a signed item_activate marker. [HIGH: selection-binding]
        if not os.path.isdir(d) or override not in board._marker_item_ids(zd, root):
            sys.stderr.write("refused: no such work item %r (run `item-activate --id %s` first)\n"
                             % (override, override))
            sys.exit(3)
        return d, root
    active = board.active_item_dir(zd, root)
    return (active or zd), root


# ---------------------------------------------------------------- commands
def cmd_init(args):
    root = paths._real(args.path or os.getcwd())
    zd = _zaude_dir(root)
    if not getattr(args, "force", False) and paths.find_project(root) is not None:
        sys.stderr.write("refused: %s already onboarded. --force to re-init.\n" % root)
        return 3
    # --force on an onboarded project must not silently DROP marker fields the minimal init
    # doesn't know about (the slug, notably) — carry them over. [ZI-006]
    prev = {}
    if paths.find_project(root) is not None:
        try:
            with open(os.path.join(zd, "project.json"), "r", encoding="utf-8") as f:
                prev = json.load(f) or {}
        except Exception:
            prev = {}
    marker = {
        "zaude_marker": paths.ZAUDE_MARKER, "schema_version": paths.SCHEMA_VERSION,
        "project_root": root, "kernel_version": _kernel_version(),
        "enforcement_mode": args.mode}
    if prev.get("slug"):
        marker["slug"] = prev["slug"]
    os.makedirs(os.path.join(zd, "artifacts"), exist_ok=True)
    trace.write_json_atomic(os.path.join(zd, "project.json"), marker)
    _write_artifact(zd, "request.json", {"id": "REQ-INTAKE", "text": args.text, "source": "operator"})
    if not trace.read_trace(zd, root, verify=False):
        trace.append_row(zd, {"kind": "init", "root": root, "mode": args.mode,
                              "intake_text": args.text}, root)
    _refresh_state(zd, root)
    print("initialized %s (mode=%s)" % (zd, args.mode))
    return 0


def _simple(frm, to, command, artifact, build_obj, extra_rows_fn=None):
    def fn(args):
        zd, root = _resolve_active(args)
        return _commit(zd, root, frm, to, command, artifact, build_obj(args),
                       extra_rows=(extra_rows_fn(args) if extra_rows_fn else None))
    return fn


def cmd_classify_risk(args):
    zd, root = _resolve_active(args)
    return _commit(zd, root, "Designed", "RiskClassified", "/classify-risk", "risk.json",
                   {"tier": args.tier}, extra_rows=[{"kind": "risk", "tier": args.tier}])


# ---------------------------------------------------------------- task-typed adaptive flows
# Approach B (engine-level collapse): a FLOW *labels* the canonical 14-state linear chain, marking
# each stage applicable (real work) or n/a (recorded honestly, never silently skipped — the state
# machine only permits the LINEAR forward walk, so even a "skipped" stage still transitions, it just
# carries an honest {"na": True} artifact instead of a real object). A flow declares its `terminal`
# state and whether it issues a release token there. `build` == today's behavior (the back-compat
# anchor). The reducer ignores the {"kind":"flow"} marker (unknown kind) and validates every
# transition is legal linear — so a flow run replays exactly like a hand-driven linear run. [Approach B]

# The canonical chain, as (from, to, command, artifact). One row per legal linear transition; this
# is the SUPERSET that _FAST_CHAIN + _SHIP_CHAIN + /ship walk. A flow's segment is a slice of this.
_CANON_CHAIN = [
    ("Intake", "Clarified", "/clarify", "requirements.json"),
    ("Clarified", "Prioritized", "/prioritize", "priority.json"),
    ("Prioritized", "Planned", "/plan", "plan.json"),
    ("Planned", "Designed", "/design", "design.json"),
    ("Designed", "RiskClassified", "/classify-risk", "risk.json"),
    ("RiskClassified", "Approved", "/approve", "approval.json"),
    ("Approved", "Implemented", "/implement", "impl.json"),
    ("Implemented", "Tested", "/test", "test-results.json"),
    ("Tested", "Reviewed", "/review", "review-ledger.json"),
    ("Reviewed", "Verified", "/verify", "verification.json"),
    ("Verified", "Shippable", "/shippable", "shippable.json"),
    ("Shippable", "Released", "/ship", "release.json"),
]

DEFAULT_FLOW = "build"

# FLOWS labels each TARGET state of the canonical chain applicable vs n/a, names the role of each
# applicable driven stage, and declares the terminal + whether the terminal issues a release token.
#   applicable : {target_state: "role-label"} — stages that carry REAL work for this task type.
#   terminal   : the state the flow ends at (closing segment drives here).
#   release    : True => the terminal is "Released" and a deploy token is issued (with the evidence
#                gate); False => a "Reviewed"-class terminal that NEVER issues a release token.
#   open_to    : the state the OPENING segment (/flow) drives to — the first real-work state.
# Any target state NOT in `applicable` (but at or before `terminal`) is recorded n/a: honest
# {"na": True} artifact, same transition row shape, legal linear transition.
FLOWS = {
    # build: all stages applicable; terminal Released. == today's behavior (back-compat anchor).
    "build": {
        "applicable": {
            "Clarified": "clarify", "Prioritized": "prioritize", "Planned": "plan",
            "Designed": "design", "RiskClassified": "classify-risk", "Approved": "approve",
            "Implemented": "implement", "Tested": "test", "Reviewed": "review",
            "Verified": "verify", "Shippable": "shippable", "Released": "ship",
        },
        "terminal": "Released", "release": True, "open_to": "Approved",
    },
    # bugfix: reproduce -> fix -> test -> review -> verify. Prioritized/Planned/Designed/Shippable n/a.
    "bugfix": {
        "applicable": {
            "Clarified": "reproduce", "Implemented": "fix", "Tested": "test",
            "Reviewed": "review", "Verified": "verify", "Released": "ship",
        },
        "terminal": "Released", "release": True, "open_to": "Approved",
    },
    # audit: scope -> investigate -> report (recorded at Implemented/Tested/Reviewed). Terminal
    # Reviewed; NO release token ever. Prioritized/Planned/Designed/Shippable n/a.
    "audit": {
        "applicable": {
            "Clarified": "scope", "Implemented": "investigate", "Tested": "evidence",
            "Reviewed": "report",
        },
        "terminal": "Reviewed", "release": False, "open_to": "Approved",
    },
    # research: like audit; terminal Reviewed; no code evidence required (the driven artifacts are
    # notes/findings, not test exit codes). No release token.
    "research": {
        "applicable": {
            "Clarified": "question", "Implemented": "investigate", "Tested": "findings",
            "Reviewed": "report",
        },
        "terminal": "Reviewed", "release": False, "open_to": "Approved",
    },
    # grooming: intake -> dedupe/rank -> publish (recorded at Implemented/Tested/Reviewed). Terminal
    # Reviewed; no release token.
    "grooming": {
        "applicable": {
            "Clarified": "intake", "Implemented": "dedupe", "Tested": "rank", "Reviewed": "publish",
        },
        "terminal": "Reviewed", "release": False, "open_to": "Approved",
    },
}


def _state_index(s):
    return st.STATES.index(s)


def active_flow(zd, root):
    """The flow currently in effect = the name on the LAST {"kind":"flow"} marker row, or
    DEFAULT_FLOW when none has ever been recorded (an OLD linear trace is therefore identical to a
    `build` flow). Read-only; presentation/projection helpers use this. [flow-aware, no-flow=today]"""
    try:
        rows = trace.read_trace(zd, root, verify=True)
    except Exception:
        return DEFAULT_FLOW
    name = DEFAULT_FLOW
    for r in rows:
        if r.get("kind") == "flow" and r.get("name") in FLOWS:
            name = r["name"]
    return name


def _flow_segment_rows(flow, start, end):
    """The slice of _CANON_CHAIN whose transitions move start -> end (inclusive of the edge that
    LANDS on `end`). Returns the list of (frm, to, cmd, artifact). Empty if start == end."""
    si, ei = _state_index(start), _state_index(end)
    return [step for step in _CANON_CHAIN
            if si <= _state_index(step[0]) and _state_index(step[1]) <= ei]


def run_flow_segment(zd, root, flow, start, end, driven=None, marker_extra=None,
                     pre_rows=None, post_rows=None):
    """Atomically record one flow segment start -> end as a single locked collapse (generalizes
    cmd_fast). ONE lock; re-read+verify the trace and assert current_state == start (fail-closed
    like cmd_fast); append ONE {"kind":"flow", "name":flow, ...} marker (reduce() ignores it); then
    for each canonical transition in the slice write its artifact ({"na":True,"flow":flow} for n/a
    stages, the driver's real object for an applicable/driven stage) and append the SAME transition
    row shape cmd_fast emits, adding "flow" and "na" keys. ONE _refresh_state. Lock released in
    finally — never a half-written trace. Returns (rc, steps) where steps is the recorded slice.

    `driven` maps a target state -> the real artifact object to write for that applicable stage; a
    target NOT in `driven` is recorded n/a. `marker_extra` merges into the flow marker row.
    `pre_rows`/`post_rows` are extra non-transition trace rows (e.g. a `risk` row before the segment,
    a `release_token` row after) appended inside the SAME lock so the collapse stays atomic.
    """
    spec = FLOWS[flow]
    steps = _flow_segment_rows(flow, start, end)
    driven = driven or {}
    lp = trace.acquire_lock(zd)
    try:
        cur = st.reduce(trace.read_trace(zd, root, verify=True))["current_state"]
        if cur != start:
            sys.stderr.write("refused: flow '%s' segment starts at %s (state=%s)\n"
                             % (flow, start, cur))
            return 3, []
        # every transition in the slice MUST be legal linear (defensive — the slice is built from
        # _CANON_CHAIN which is exactly the linear chain, but assert it so a future edit can't sneak
        # an illegal edge past the reducer's validating replay).
        for frm, to, _cmd, _art in steps:
            if not st.can_transition(frm, to):
                sys.stderr.write("refused: flow '%s' has illegal transition %s -> %s\n"
                                 % (flow, frm, to))
                return 3, []
        marker = {"kind": "flow", "name": flow, "segment": "%s->%s" % (start, end),
                  "terminal": spec["terminal"]}
        marker.update(marker_extra or {})
        trace.append_row(zd, marker, root)
        for r in (pre_rows or []):
            trace.append_row(zd, r, root)
        applicable = spec["applicable"]
        for frm, to, cmd, art in steps:
            is_applicable = to in applicable
            if to in driven:
                obj = driven[to]
            elif is_applicable:
                obj = {"flow": flow, "stage": applicable[to]}
            else:
                obj = {"na": True, "flow": flow}
            _write_artifact(zd, art, obj)
            trace.append_row(zd, {"kind": "transition", "from": frm, "to": to,
                                  "command": cmd, "artifact": art,
                                  "flow": flow, "na": (not is_applicable)}, root)
        for r in (post_rows or []):
            trace.append_row(zd, r, root)
        _refresh_state(zd, root)
    finally:
        trace.release_lock(lp)
    return 0, steps


_FAST_CHAIN = [("Intake", "Clarified", "/clarify", "requirements.json"),
               ("Clarified", "Prioritized", "/prioritize", "priority.json"),
               ("Prioritized", "Planned", "/plan", "plan.json"),
               ("Planned", "Designed", "/design", "design.json"),
               ("Designed", "RiskClassified", "/classify-risk", "risk.json"),
               ("RiskClassified", "Approved", "/approve", "approval.json")]

_SHIP_CHAIN = [("Approved", "Implemented", "/implement", "impl.json"),
               ("Implemented", "Tested", "/test", "test-results.json"),
               ("Tested", "Reviewed", "/review", "review-ledger.json"),
               ("Reviewed", "Verified", "/verify", "verification.json"),
               ("Verified", "Shippable", "/shippable", "shippable.json")]


def cmd_fast(args):
    """Fast lane for small/low-risk work: auto-complete Intake->Approved in ONE command so
    coding flows immediately. The full chain is still recorded in the trace (honest audit),
    you just don't run 6 commands. High-risk (T3/T4) is refused -> use the full chain. [Deen]"""
    zd, root = _resolve_active(args)
    if args.tier in gates.HIGH_RISK:
        sys.stderr.write("refused: fast-lane is for low/medium risk; %s needs the full chain "
                         "(/design -> /classify-risk -> /approve).\n" % args.tier)
        return 3
    lp = trace.acquire_lock(zd)
    try:
        cur = st.reduce(trace.read_trace(zd, root, verify=True))["current_state"]
        if cur != "Intake":
            sys.stderr.write("refused: fast-lane starts at Intake (state=%s)\n" % cur); return 3
        trace.append_row(zd, {"kind": "risk", "tier": args.tier}, root)
        for frm, to, cmd, art in _FAST_CHAIN:
            _write_artifact(zd, art, {"fast_lane": True, "note": args.note, "tier": args.tier})
            trace.append_row(zd, {"kind": "transition", "from": frm, "to": to,
                                  "command": cmd, "artifact": art, "fast": True}, root)
        _refresh_state(zd, root)
    finally:
        trace.release_lock(lp)
    print("fast-lane (%s): Intake -> Approved in one step — coding unblocked. '%s'" % (args.tier, args.note))
    return 0


def cmd_fast_ship(args):
    """Fast ship for small/low-risk work: Approved -> Released in ONE command. The ONE gate that
    stays is the evidence gate — it REFUSES to ship if tests didn't pass. High-risk uses the
    full review+verify chain. [Deen: light, but never ship broken]"""
    zd, root = _resolve_active(args)
    proj = st.reduce(trace.read_trace(zd, root, verify=True))
    if proj.get("risk_tier") in gates.HIGH_RISK:
        sys.stderr.write("refused: fast-ship is low/medium only; %s needs the full chain.\n"
                         % proj.get("risk_tier")); return 3
    if int(args.tested_exit) != 0:
        sys.stderr.write("refused: tests did not pass (exit %s) — fast-ship will not ship "
                         "broken code.\n" % args.tested_exit); return 3
    if proj["current_state"] != "Approved":
        sys.stderr.write("refused: fast-ship starts at Approved (state=%s)\n" % proj["current_state"])
        return 3
    arts = {"impl.json": {"fast": True},
            "test-results.json": {"cmd": args.tested_cmd, "exit": 0},
            "review-ledger.json": {"unresolved_critical_high": 0, "fast": True},
            "verification.json": {"built": "ok", "health": "tests green", "fast": True},
            "shippable.json": {"all_gates": "green"}}
    lp = trace.acquire_lock(zd)
    try:
        for frm, to, cmd, art in _SHIP_CHAIN:
            _write_artifact(zd, art, arts[art])
            trace.append_row(zd, {"kind": "transition", "from": frm, "to": to,
                                  "command": cmd, "artifact": art, "fast": True}, root)
        _write_artifact(zd, "release.json", {"deploy_id": args.deploy_id, "fast": True})
        trace.append_row(zd, {"kind": "release_token", "expires_at": time.time() + 3600,
                              "scope": "deploy"}, root)
        trace.append_row(zd, {"kind": "transition", "from": "Shippable", "to": "Released",
                              "command": "/ship", "artifact": "release.json", "fast": True}, root)
        _refresh_state(zd, root)
    finally:
        trace.release_lock(lp)
    print("fast-ship (%s): Approved -> Released. tests passed (exit 0); deploy token issued."
          % (proj.get("risk_tier") or "low"))
    return 0


def cmd_flow(args):
    """OPEN a task-typed adaptive flow (Approach B). Records the flow's OPENING segment Intake ->
    first real-work state (open_to) as ONE atomic locked collapse: n/a stages for this task type are
    recorded honestly ({"na":True}); applicable stages get a real driven artifact. Refuses high-risk
    (T3/T4) like /fast (a flow is the light, task-shaped lane; high-risk uses the full chain).
    Unknown --type => clean rc-3 refusal, no lock taken, no partial write. [Approach B]"""
    zd, root = _resolve_active(args)
    flow = args.type
    if flow not in FLOWS:
        sys.stderr.write("refused: unknown flow type '%s' (known: %s)\n"
                         % (flow, ", ".join(sorted(FLOWS)))); return 3
    if args.tier in gates.HIGH_RISK:
        sys.stderr.write("refused: flows are the light task-shaped lane (low/medium risk); %s needs "
                         "the full chain (/design -> /classify-risk -> /approve).\n" % args.tier)
        return 3
    spec = FLOWS[flow]
    # the opening segment passes through RiskClassified -> record the tier so the projection's
    # risk_tier is set (mirrors cmd_fast's risk row), and drive the Clarified stage with the note.
    driven = {"Clarified": {"flow": flow, "stage": spec["applicable"].get("Clarified", "open"),
                            "note": args.note}}
    rc, steps = run_flow_segment(zd, root, flow, "Intake", spec["open_to"], driven=driven,
                                 marker_extra={"phase": "open", "note": args.note,
                                               "tier": args.tier},
                                 pre_rows=[{"kind": "risk", "tier": args.tier}])
    if rc != 0:
        return rc
    na = [to for (_f, to, _c, _a) in steps if to not in spec["applicable"]]
    print("flow '%s' (%s): Intake -> %s — work unblocked. n/a stages recorded honestly: %s. '%s'"
          % (flow, args.tier, spec["open_to"], ", ".join(na) or "(none)", args.note))
    return 0


def cmd_flow_finish(args):
    """CLOSE a task-typed adaptive flow (Approach B). Records the CLOSING segment from the current
    state to the flow's terminal as ONE atomic locked collapse. For a terminal=="Released" flow this
    KEEPS cmd_fast_ship's evidence gate — it REFUSES on a non-zero --tested-exit and issues a release
    token at Released. For a terminal=="Reviewed" flow (audit/research/grooming) it issues NO release
    token ever (the work is investigation/grooming, not a deploy). Unknown --type => clean rc-3
    refusal, no lock taken, no partial write. [Approach B]"""
    zd, root = _resolve_active(args)
    flow = args.type
    if flow not in FLOWS:
        sys.stderr.write("refused: unknown flow type '%s' (known: %s)\n"
                         % (flow, ", ".join(sorted(FLOWS)))); return 3
    # flow-finish CLOSES a flow OPENED by /flow. Require an explicit open marker: active_flow()
    # defaults to "build" on a no-flow trace, which would otherwise let `flow-finish --type build`
    # collapse Intake->Released (token) bypassing /flow's opening + tier check. [codex review HIGH]
    if not any(r.get("kind") == "flow" and r.get("phase") == "open"
               for r in trace.read_trace(zd, root, verify=True)):
        sys.stderr.write("refused: no open flow — run `/zflow --type <type>` first "
                         "(flow-finish only closes a flow opened by /zflow).\n"); return 3
    # bind finish to the flow that was actually OPENED — never let --type silently switch the flow
    # type at finish (e.g. open audit [no token] then finish as bugfix [token]). [codex review HIGH]
    opened = active_flow(zd, root)
    if flow != opened:
        sys.stderr.write("refused: flow-finish --type %s but the OPEN flow is '%s' — finish the "
                         "flow you opened: flow-finish --type %s.\n" % (flow, opened, opened))
        return 3
    spec = FLOWS[flow]
    terminal = spec["terminal"]
    proj = st.reduce(trace.read_trace(zd, root, verify=True))
    if proj.get("risk_tier") in gates.HIGH_RISK:
        sys.stderr.write("refused: flows are low/medium only; %s needs the full chain.\n"
                         % proj.get("risk_tier")); return 3
    start = proj["current_state"]
    if _state_index(start) >= _state_index(terminal):
        sys.stderr.write("refused: flow '%s' already at/after its terminal %s (state=%s)\n"
                         % (flow, terminal, start)); return 3
    # EVIDENCE GATE — only for a release-issuing terminal (Released): a non-zero tested-exit REFUSES
    # before any write, exactly like cmd_fast_ship. Reviewed-terminal flows have no code-evidence
    # gate (research needs no exit code; audit/grooming record findings, not a green test run).
    driven = {}
    post = None
    if spec["release"]:
        # FIX 1 (HIGH): a RELEASE flow MUST present test evidence. Omitting --tested-exit no longer
        # defaults to a phantom "0" that silently passes the gate, "ships", and mints a release token.
        if args.tested_exit is None:
            sys.stderr.write("refused: flow '%s' is a release flow — pass --tested-exit <code> "
                             "(0 = tests passed). flow-finish will not ship without test evidence.\n"
                             % flow); return 3
        if int(args.tested_exit) != 0:
            sys.stderr.write("refused: tests did not pass (exit %s) — flow-finish will not ship "
                             "broken code.\n" % args.tested_exit); return 3
        driven = {"Tested": {"cmd": args.tested_cmd, "exit": 0},
                  "Released": {"deploy_id": args.deploy_id, "flow": flow}}
        post = [{"kind": "release_token", "expires_at": time.time() + 3600, "scope": "deploy"}]
    rc, steps = run_flow_segment(zd, root, flow, start, terminal, driven=driven,
                                 marker_extra={"phase": "finish"}, post_rows=post)
    if rc != 0:
        return rc
    if spec["release"]:
        print("flow '%s': %s -> %s. tests passed (exit 0); deploy token issued."
              % (flow, start, terminal))
    else:
        print("flow '%s': %s -> %s. NO release token (review/investigation terminal)."
              % (flow, start, terminal))
    return 0


# seat logic extracted to lib/review_seats.py (finding E); re-exported for a stable API.
from lib.review_seats import (  # noqa: E402
    _seat, _panel_seat, _codex_review_seat, _opencode_review_seat, _kimi_review_seat,
    _glm_review_seat, panel_skip_block)


def cmd_review(args):
    """Tested -> Reviewed. Records the GRACEFUL codex seat (best-effort; never blocks). The ship
    gate still reads only `unresolved_critical_high`, so a codex 'fail' the driver wants to honor
    must be reflected there by the driver — codex never sets the gate by itself."""
    zd, root = _resolve_active(args)
    tier = st.reduce(trace.read_trace(zd, root, verify=True))["risk_tier"]
    unresolved = int(args.unresolved)
    # WRITE-FREE early refusal: a seat explicitly turned off/never at a CLEAN high-risk review with no
    # ack is refused BEFORE any seat is built, so NO seat health-cache (codex.json/opencode.json) is
    # even touched. (The post-build panel_skip_block below additionally catches the available-but-not-
    # run case; building a seat only updates its own gitignored health-cache, never the trace/ledger.)
    # [codex review HIGH: keep the off/never refusal fully write-free]
    if unresolved == 0 and tier in gates.HIGH_RISK:
        for _nm, _mode, _ack in (("codex", getattr(args, "codex", "auto"),
                                  getattr(args, "skip_codex_ack", None)),
                                 ("opencode", getattr(args, "opencode", "auto"),
                                  getattr(args, "skip_opencode_ack", None)),
                                 ("kimi", getattr(args, "kimi", "auto"),
                                  getattr(args, "skip_kimi_ack", None)),
                                 ("glm", getattr(args, "glm", "auto"),
                                  getattr(args, "skip_glm_ack", None))):
            if _mode in ("off", "never") and not _ack:
                sys.stderr.write("refused: /review cannot record a CLEAN review — the %s seat is "
                                 "turned %s at %s without acknowledgement. Run it and pass "
                                 "--%s-verdict pass|concerns|fail, or record a deliberate skip with "
                                 "--skip-%s-ack \"<reason>\".\n" % (_nm, _mode, tier, _nm, _nm))
                return 3
    # FOUR best-effort external seats (codex + opencode + kimi + glm); each is independent and NONE touches
    # `unresolved_critical_high` — the ship gate reads only that, so no seat can gate. The driver folds
    # any verdict it wants to HONOR into --unresolved itself.
    seats = {"codex": _codex_review_seat(zd, args, tier),
             "opencode": _opencode_review_seat(zd, args, tier),
             "kimi": _kimi_review_seat(zd, args, tier),
             "glm": _glm_review_seat(zd, args, tier)}
    # PANEL-ENFORCEMENT GATE (high-risk, clean-review only): a CLEAN review (no unresolved
    # CRITICAL/HIGH) must NOT be recordable while a model-diverse seat that WAS AVAILABLE (or turned
    # off) is silently skipped — the diagnosed hole. Refuse BEFORE any write/trace append (write
    # NOTHING, return 3) unless that seat was run (a verdict) or deliberately acked. Seats stay
    # best-effort: a genuinely un-runnable reviewer (missing/noauth/no_credit/error) never fires, and
    # the kernel still makes ZERO external AI calls. unresolved>0 bypasses (already not clean).
    if unresolved == 0:
        blocked = panel_skip_block(tier, seats)
        if blocked is not None:
            name, reason = blocked
            sys.stderr.write("refused: /review cannot record a CLEAN review — the %s seat was "
                             "AVAILABLE (%s) but skipped without acknowledgement. Run it and pass "
                             "--%s-verdict pass|concerns|fail, or record a deliberate skip with "
                             "--skip-%s-ack \"<reason>\".\n" % (name, reason, name, name))
            return 3
    obj = {"findings_summary": args.summary, "unresolved_critical_high": unresolved,
           "risk_tier_at_review": tier, "review_seats": seats}
    return _commit(zd, root, "Tested", "Reviewed", "/review", "review-ledger.json", obj)


def cmd_verify(args):
    zd, root = _resolve_active(args)
    obj = {"built_artifact_check": args.built, "health": args.health, "live_probe": args.probe}
    return _commit(zd, root, "Reviewed", "Verified", "/verify", "verification.json", obj)


def cmd_ship(args):
    """Shippable -> Released. Refuses unless the review ledger is CLEAN and verification
    exists; issues a release-token that unblocks deploy commands. [R7]"""
    zd, root = _resolve_active(args)
    ledger = _read_artifact(zd, "review-ledger.json")
    if not ledger or ledger.get("unresolved_critical_high", 1) != 0:
        sys.stderr.write("refused: /ship blocked — review ledger missing or has unresolved "
                         "CRITICAL/HIGH findings.\n")
        return 3
    if not _read_artifact(zd, "verification.json"):
        sys.stderr.write("refused: /ship blocked — no verification.json (run /verify).\n")
        return 3
    # the manual chain must not ship failing tests either (fast-ship/flow-finish already refuse;
    # this closes the /ship hole — ZI-005). MISSING/unreadable test evidence fails CLOSED like the
    # sibling ledger/verification checks (every legal chain writes it — absence means tampering or
    # corruption; codex r2 M). A present artifact without an exit key (legacy shape) still passes.
    # The explicit, logged escape for legacy traces: /zwaive --gate test-evidence (lens M).
    tr = _read_artifact(zd, "test-results.json")
    bad = ("missing/unreadable" if tr is None
           else ("exit %s (non-zero)" % tr.get("exit")
                 if tr.get("exit") not in (None, 0) and not tr.get("allow_fail_reason") else None))
    if bad:
        waived = {w.replace("_", "-") for w in
                  (_projection_out(zd, root).get("waived_gates") or [])}
        if "test-evidence" not in waived:
            sys.stderr.write("refused: /ship blocked — test evidence is %s. Fix and re-record the "
                             "test evidence, or record an explicit logged waiver: "
                             "/zwaive --gate test-evidence --reason \"...\".\n" % bad)
            return 3
    token_row = {"kind": "release_token", "expires_at": time.time() + 3600, "scope": "deploy"}
    rel = {"deploy_id": args.deploy_id, "health": "pending", "rollback_path": args.rollback}
    return _commit(zd, root, "Shippable", "Released", "/ship", "release.json", rel,
                   extra_rows=[token_row])


def cmd_waive(args):
    zd, root = _resolve_active(args)
    lp = trace.acquire_lock(zd)
    try:
        trace.append_row(zd, {"kind": "waiver", "gate": args.gate, "reason": args.reason,
                              "approved_by": args.by, "expires_at": None}, root)
        _refresh_state(zd, root)
    finally:
        trace.release_lock(lp)
    print("waiver recorded for gate=%s (by %s)" % (args.gate, args.by))
    return 0


def cmd_test(args):
    """Record test evidence (Implemented -> Tested) — honest by construction [ZI-002/ZI-005]:
    --run "<cmd>" executes the command HERE and records the REAL exit code (attested_by=kernel);
    --cmd + --exit records driver-attested evidence. A non-zero exit REFUSES the transition
    unless an explicit --allow-fail "<reason>" is recorded alongside it."""
    if bool(args.run) == bool(args.cmd):
        sys.stderr.write("refused: pass exactly one of --run \"<command>\" (kernel-executed) "
                         "or --cmd \"<what ran>\" --exit <code> (attested).\n")
        return 3
    if args.run and args.exit is not None:
        # never let an attested --exit sit silently next to a kernel-run — the REAL exit wins,
        # so an ignored flag would be exactly the ambiguity this feature exists to kill.
        sys.stderr.write("refused: --exit cannot be combined with --run (the kernel records the "
                         "REAL exit code).\n")
        return 3
    if args.run:
        # Resolve + pre-check the lifecycle state BEFORE spawning anything: the operator's command
        # must not burn a 20-minute run into a guaranteed refusal, and it must execute in the
        # RESOLVED project root, not the invocation subdir (panel round-2: kimi HIGH, lens M).
        # The authoritative check remains _simple's locked re-verify at commit time.
        zd, root = _resolve_active(args)
        cur = _projection_out(zd, root).get("current_state")
        if cur != "Implemented":
            sys.stderr.write("refused: /test requires state=Implemented but state=%s — nothing "
                             "was executed.\n" % cur)
            return 3
        t0 = time.time()
        # Output goes to a spooled temp FILE, never RAM (a noisy run must not exhaust memory),
        # and the tail is decoded bytes-first with errors="replace" (binary output must never
        # crash the kernel or falsely record exit 127 — panel round-1: codex HIGH, glm C2/H2).
        try:
            with tempfile.TemporaryFile() as tf:
                p = subprocess.Popen(args.run, shell=True, cwd=root, stdin=subprocess.DEVNULL,
                                     stdout=tf, stderr=subprocess.STDOUT)
                timed_out = False
                try:
                    code = p.wait(timeout=args.timeout)
                except subprocess.TimeoutExpired:
                    # shell=True children can survive a bare kill — take the whole tree down
                    # best-effort (panel round-1: codex MEDIUM).
                    if os.name == "nt":
                        subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"],
                                       capture_output=True)
                    else:
                        p.kill()
                    try:
                        p.wait(timeout=10)
                    except Exception:
                        pass
                    code, timed_out = 124, True
                tf.seek(0, os.SEEK_END)
                size = tf.tell()
                tf.seek(max(0, size - 4000))
                tail = tf.read().decode("utf-8", "replace")[-2000:]
                if timed_out:
                    tail = ("timed out after %ss\n" % args.timeout) + tail
        except Exception as e:
            code, tail = 127, "could not execute: %s" % str(e)[:200]
        payload = {"cmd": args.run, "exit": code, "attested_by": "kernel",
                   "duration_s": round(time.time() - t0, 1), "output_tail": tail}
    else:
        if args.exit is None:
            sys.stderr.write("refused: --cmd requires --exit <code>.\n")
            return 3
        code = args.exit
        payload = {"cmd": args.cmd, "exit": code, "attested_by": "driver"}
    if code != 0:
        if not args.allow_fail:
            sys.stderr.write("refused: test exit %d != 0 — fix the failure, or record an explicit "
                             "--allow-fail \"<reason>\" (logged in the artifact).\n" % code)
            return 3
        payload["allow_fail_reason"] = args.allow_fail
    return _simple("Implemented", "Tested", "/test", "test-results.json", lambda a: payload)(args)


def cmd_onboard(args):
    """Scaffold a project INTO the framework: .zaude state + vault + git. [L11]
    Re-running on an onboarded project APPLIES an EXPLICITLY requested enforcement mode to the
    existing marker (previously a silent no-op that echoed the requested mode back — ZI-006).
    A BROKEN (present-but-corrupt) marker REFUSES — it must never be silently replaced, because
    the hook fails closed on it and the corrupt file is tamper evidence (panel round-2: lens HIGH)."""
    root = paths._real(args.path or os.getcwd())
    zd = _zaude_dir(root)
    mp = os.path.join(zd, "project.json")
    resolved = paths.resolve(root)
    if resolved.get("status") == "broken":
        sys.stderr.write("refused: .zaude/project.json is present but unreadable (%s) — the hook "
                         "fails closed on it. Diagnose with /zdoctor; recover explicitly with "
                         "`zaude init --force` only if you accept re-initializing the marker.\n"
                         % resolved.get("reason", "corrupt marker"))
        return 3
    if resolved.get("status") == "none":
        mode = args.mode or "enforce"
        os.makedirs(os.path.join(zd, "artifacts"), exist_ok=True)
        trace.write_json_atomic(mp, {
            "zaude_marker": paths.ZAUDE_MARKER, "schema_version": paths.SCHEMA_VERSION,
            "project_root": root, "kernel_version": _kernel_version(),
            "enforcement_mode": mode, "slug": args.slug})
        _write_artifact(zd, "request.json", {"id": "REQ-INTAKE", "text": args.text, "source": "operator"})
        if not trace.read_trace(zd, root, verify=False):
            trace.append_row(zd, {"kind": "init", "root": root, "mode": mode,
                              "intake_text": args.text}, root)
        _refresh_state(zd, root)
    elif args.mode is not None:
        # explicit --mode on an onboarded project = a mode flip: locked read-modify-write + a
        # signed mode_change row so the flip is auditable (panel round-2: kimi M, lens M).
        lp = trace.acquire_lock(zd)
        try:
            with open(mp, "r", encoding="utf-8") as f:
                marker = json.load(f)
            if marker.get("enforcement_mode") != args.mode:
                old = marker.get("enforcement_mode")
                marker["enforcement_mode"] = args.mode
                trace.write_json_atomic(mp, marker)
                try:
                    trace.append_row(zd, {"kind": "mode_change", "from": old, "to": args.mode}, root)
                except Exception:
                    # never leave a flipped marker without its audit row — revert, then refuse
                    marker["enforcement_mode"] = old
                    trace.write_json_atomic(mp, marker)
                    raise
        except Exception:
            trace.release_lock(lp)
            sys.stderr.write("refused: could not read/update .zaude/project.json — run /zdoctor.\n")
            return 3
        trace.release_lock(lp)
    try:
        with open(mp, "r", encoding="utf-8") as f:
            applied_mode = json.load(f).get("enforcement_mode", "?")
    except Exception:
        applied_mode = "?"
    vd, created = onboard.scaffold_vault(root, args.slug, args.stack, args.text)
    gited = onboard.git_init(root)
    print("onboarded '%s' (%s)" % (args.slug, args.stack))
    print("  state : %s (mode=%s)" % (_projection_out(zd, root)["current_state"], applied_mode))
    print("  vault : %s  (%d files scaffolded)" % (os.path.relpath(vd, root), len(created)))
    print("  git   : %s" % ("initialized" if gited else "already a repo"))
    print("  pm    : local backlog ready (offline — provide a GitHub token to sync to Projects v2)")
    return 0


def _board(zd, root):
    return pm.pm_board(trace.read_trace(zd, root, verify=True))


def cmd_pm_add(args):
    zd, root = _resolve(args)
    iid = pm.next_intake_id(_board(zd, root))
    lp = trace.acquire_lock(zd)
    try:
        trace.append_row(zd, pm.intake_row(iid, args.note), root)
    finally:
        trace.release_lock(lp)
    print("intake %s added: %s" % (iid, pm._title_from(args.note)))
    return 0


def cmd_promote(args):
    zd, root = _resolve(args)
    board = _board(zd, root)
    if args.intake not in board["_all_intakes"]:
        sys.stderr.write("no such intake %s\n" % args.intake); return 3
    if board["_all_intakes"][args.intake]["promoted"]:
        sys.stderr.write("intake %s already promoted\n" % args.intake); return 3
    work_id = pm.next_work_id(board)
    tasks = [t.strip() for t in (args.tasks or "").split(";") if t.strip()]
    bugs = [b.strip() for b in (args.bugs or "").split(";") if b.strip()]
    child_ids = ["%s-%d" % (work_id, i + 1) for i in range(len(tasks) + len(bugs))]
    rows = pm.promote_rows(args.intake, work_id, args.title, args.story, args.ac, tasks, bugs,
                           child_ids, priority=args.priority, risk=args.risk)
    lp = trace.acquire_lock(zd)
    try:
        for r in rows:
            trace.append_row(zd, r, root)
    finally:
        trace.release_lock(lp)
    print("promoted %s -> %s  (Feature: %s)" % (args.intake, work_id, args.title))
    print("  user story: %s" % args.story)
    print("  children:   %d tech-tasks, %d bugs" % (len(tasks), len(bugs)))
    return 0


def cmd_pm_move(args):
    zd, root = _resolve(args)
    lp = trace.acquire_lock(zd)
    try:
        trace.append_row(zd, {"kind": "pm_move", "work_id": args.work_id, "to": args.to}, root)
    finally:
        trace.release_lock(lp)
    print("board: %s -> %s" % (args.work_id, args.to))
    return 0


# Board-affecting trace kinds (lifecycle status + intake/promote/workitem/move). Used to detect a
# board that has drifted from GitHub since the last /pm-sync (finding #3.1). [L13]
_PM_BOARD_KINDS = ("transition", "pm_intake", "pm_promote", "pm_workitem", "pm_move")


def _pm_unsynced(rows):
    """Count board-affecting trace rows appended AFTER the last `pm_synced` row — i.e. unsynced
    changes the GitHub board has not yet seen. 0 = board is in sync (or nothing to sync)."""
    last = -1
    for i, r in enumerate(rows):
        if r.get("kind") == "pm_synced":
            last = i
    return sum(1 for r in rows[last + 1:] if r.get("kind") in _PM_BOARD_KINDS)


def cmd_board(args):
    zd, root = _resolve(args)
    rows = trace.read_trace(zd, root, verify=True)
    n_stale = _pm_unsynced(rows)
    if n_stale:
        print("! board is STALE — %d change(s) since the last /pm-sync. Run /pm-sync to push them "
              "to GitHub.\n" % n_stale)
    b = _board(zd, root)
    print("INTAKE  (Ziad's column — drop ideas here):")
    print("  (empty)" if not b["intake"] else "", end="")
    for it in b["intake"]:
        print("  %-6s %s" % (it["id"], it["title"]))
    print("BACKLOG (agent-managed):")
    feats = [(w, i) for w, i in b["items"].items() if i["type"] == "feature"]
    print("  (empty)" if not feats else "", end="")
    items_dir = os.path.join(zd, "items")
    for w, i in feats:
        # show the item's REAL lifecycle state from its signed sub-trace when one exists —
        # the stored pm-layer status lags behind (read-only; same source pm-sync pushes). [ZI-008]
        sp_ = os.path.join(items_dir, w, "state.json")
        live = (_load_json(sp_, {}) or {}).get("current_state") if os.path.isfile(sp_) else None
        print("  [FEATURE]  %-16s %s   <%s>" % (w, i["title"], live or i["status"]))
        for cw, ci in b["items"].items():
            if ci.get("parent") == w:
                print("     [%-9s] %-18s %s" % (ci["type"], cw, ci["title"]))
    return 0


def cmd_dod(args):
    """Definition-of-Done / autonomous-loop end-condition. DoD = the work reached its flow's TERMINAL
    WITH real evidence (passing tests + verification — but ONLY the evidence the flow marks
    applicable) AND the intake column is empty. This is 'tier-4 as DoD' — the loop stops on real
    done-with-evidence, NOT on 'looks healthy'. For build/bugfix (terminal Released) the condition is
    unchanged. A no-flow (old linear) trace defaults to `build` => EXACT current behavior. Exit 0 =
    DoD met (loop may stop); exit 2 = keep the loop running. [Deen: tier-4=DoD; terminal-aware]

    P4 (behavior-preserving): the per-item TERMINAL+evidence predicate is FACTORED OUT to
    board.item_done(); cmd_dod evaluates it against the ACTIVE item's sub-trace (or the root, legacy)
    and ANDs in the BOARD-level "intake empty" condition — IDENTICAL to today on a no-items project."""
    from lib import board
    zd, root = _resolve_active(args)
    pred = board.item_done(zd, root)   # per-item terminal+evidence predicate (factored out)
    open_intake = len(_board(_resolve(args)[0], root)["intake"])  # intake is a ROOT/board fact
    dod = pred["met"] and open_intake == 0
    print(json.dumps({
        "dod_met": dod,
        "flow": pred["flow"],
        "terminal": pred["terminal"],
        "lifecycle_state": pred["lifecycle_state"],
        "has_passing_tests": pred["has_passing_tests"],
        "has_verification_evidence": pred["has_verification_evidence"],
        "open_intake_items": open_intake,
        "loop_should_continue": not dod,
        "verdict": "DoD MET — tier-4 done with evidence; loop may stop"
                   if dod else "NOT done — keep the loop running (no 'looks healthy' stop)",
    }, indent=2))
    return 0 if dod else 2


# ---------------------------------------------------------------- P4: parallel board commands
def cmd_item_activate(args):
    """Create (lazily) the active work item's OWN single-track signed sub-trace under
    .zaude/items/<id>/ and record {"kind":"item_activate"} on the ROOT trace. Idempotent: re-running
    on an existing item re-records the marker without resetting its state. Uses the ROOT (_resolve)
    — the board itself, not an item's lifecycle, owns activation. [P4]"""
    from lib import board
    zd, root = _resolve(args)
    bd = board._root_board(zd, root)
    if args.id not in bd["items"]:
        sys.stderr.write("refused: %s is not a promoted backlog item (run /zpromote first; "
                         "/zboard lists ids)\n" % args.id); return 3
    try:
        d = board.activate_item(zd, root, args.id)
    except ValueError as e:
        sys.stderr.write("refused: %s\n" % e); return 3
    print("item-activate: %s -> %s (single-track sub-trace ready)"
          % (args.id, os.path.relpath(d, root)))
    return 0


def cmd_active_set(args):
    """Focus the autonomous loop on ONE work item (write the `active` pointer + record
    {"kind":"active_set"} on the ROOT trace). `--id ""`/`--clear` clears the active item back to
    root/legacy. Refuses an id whose sub-trace does not exist (activate it first). [P4]"""
    from lib import board
    zd, root = _resolve(args)
    if not getattr(args, "clear", False) and not args.id:
        sys.stderr.write("refused: pass --id <work-id> to focus an item, or --clear to clear "
                         "the active item.\n"); return 3
    iid = None if getattr(args, "clear", False) else (args.id or None)
    if iid is not None:
        if not board._valid_item_id(iid):
            sys.stderr.write("refused: invalid work id %r\n" % iid); return 3
        idir = board.item_dir(zd, iid)
        if idir is None:
            sys.stderr.write("refused: invalid work id %r\n" % iid); return 3
        if not os.path.isdir(idir):
            sys.stderr.write("refused: no sub-trace for %s — run `item-activate --id %s` first\n"
                             % (iid, iid)); return 3
    # set_active binds SELECTION to a committed marker: focusing an unactivated id (no signed marker —
    # crash orphan / planted dir) raises ValueError, which we surface as a clean refusal, not a crash.
    try:
        board.set_active(zd, root, iid)
    except ValueError as e:
        sys.stderr.write("refused: %s\n" % e); return 3
    print("active-set: %s" % (iid if iid is not None else "(cleared — back to root/legacy)"))
    return 0


def cmd_board_next(args):
    """Autonomous MULTI-ITEM loop helper: print the next BOARD-level action (promote an intake idea /
    activate a promoted item / focus + drive an item / board-DoD MET), in priority order. Read-only;
    exit 0. The driver runs the printed action, then calls board-next again. [P4]"""
    from lib import board
    zd, root = _resolve(args)
    action, done = board.board_next(zd, root)
    if getattr(args, "as_json", False):
        print(json.dumps({"next_action": action, "board_dod_reached": done}))
        return 0
    if done:
        print("board-DoD MET — every promoted item is done-with-evidence and intake is empty.")
    else:
        print("board-next: %s" % action)
    return 0


def cmd_board_dod(args):
    """BOARD-level Definition-of-Done for the multi-item loop: met == intake empty AND every promoted
    backlog item has a sub-trace AND each is item_done. Exit 0 = board DoD met (the outer loop may
    stop); exit 2 = keep looping. A legacy project (no items/ dir) collapses to today's cmd_dod on the
    root trace. [P4]"""
    from lib import board
    zd, root = _resolve(args)
    if not os.path.isdir(board.items_root(zd)):
        # legacy: no parallel board -> board-dod == cmd_dod on the root (exact back-compat).
        return cmd_dod(args)
    bd = board.board_dod(zd, root)
    print(json.dumps({
        "board_dod_met": bd["met"],
        "items_total": bd["items_total"],
        "items_done": bd["items_done"],
        "unactivated_promoted": bd["unactivated_promoted"],
        "unfinished_items": bd["unfinished_items"],
        "open_intake_items": bd["open_intake_items"],
        "loop_should_continue": not bd["met"],
        "verdict": "BOARD-DoD MET — every promoted item done-with-evidence; intake empty"
                   if bd["met"] else "NOT done — keep the multi-item loop running",
    }, indent=2))
    return 0 if bd["met"] else 2


def _pm_dir(zd):
    d = os.path.join(zd, "pm")
    os.makedirs(d, exist_ok=True)
    return d


def _load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _slug(zd):
    try:
        with open(os.path.join(zd, "project.json"), "r", encoding="utf-8") as f:
            return json.load(f).get("slug")
    except Exception:
        return None


def cmd_pm_init(args):
    """Provision the GitHub Projects v2 board: repo + labels + Intake-first Status column +
    Type/Priority/Risk/work_id fields. Stores NON-secret config in .zaude/pm/. [L13]"""
    zd, root = _resolve(args)
    from lib import pm_github
    if not pm_github.have_token():
        sys.stderr.write("no GitHub token; offline local backlog only.\n"); return 1
    cfg = pm_github.provision(args.login, args.repo, args.title)
    pmd = _pm_dir(zd)
    trace.write_json_atomic(os.path.join(pmd, "github.json"), cfg)
    if not os.path.exists(os.path.join(pmd, "github-map.json")):
        trace.write_json_atomic(os.path.join(pmd, "github-map.json"), {})
    print("pm board provisioned (Intake-first columns + labels + fields): %s" % cfg["url"])
    return 0


def cmd_pm_sync(args):
    """Push the local board to GitHub (create/update real issues + labels + columns + fields).
    Idempotent. Token stays in the secret backend; only the URL is recorded to the trace. [L13]"""
    zd, root = _resolve(args)
    from lib import pm_github
    if not pm_github.have_token():
        sys.stderr.write("no GitHub token; offline.\n"); return 1
    pmd = _pm_dir(zd)
    cfg = _load_json(os.path.join(pmd, "github.json"), None)
    if cfg is None:
        if not (args.login and args.repo):
            sys.stderr.write("first sync needs --login and --repo (or run pm-init first).\n"); return 3
        cfg = pm_github.provision(args.login, args.repo, args.title or "Zaude — Product Backlog")
        trace.write_json_atomic(os.path.join(pmd, "github.json"), cfg)
    # Self-heal the Status field to the canonical 6-column pipeline on every sync (idempotent), so an
    # older board with the long lifecycle columns is migrated without a manual re-provision. [pipeline]
    cfg = pm_github.reconcile_status(cfg)
    trace.write_json_atomic(os.path.join(pmd, "github.json"), cfg)
    board = _board(zd, root)
    for _wid, i in board["items"].items():
        if i["type"] == "feature":
            i["slug"] = _slug(zd) or "project"
    # Advance each item's board status to its REAL lifecycle state, read from the item's signed
    # sub-trace (items/<id>/state.json). Without this the pm-layer status stays frozen at its creation
    # default ("Backlog") and the GitHub pipeline never moves — clarify..close all live in the sub-trace.
    # [pipeline-status fix] Falls back silently to the existing status when no sub-trace exists.
    _items_dir = os.path.join(zd, "items")
    for _wid, i in board["items"].items():
        _sp = os.path.join(_items_dir, _wid, "state.json")
        if os.path.isfile(_sp):
            _cs = (_load_json(_sp, {}) or {}).get("current_state")
            if _cs:
                i["status"] = _cs
    mapp = os.path.join(pmd, "github-map.json")
    # hold the lock across the whole sync so two pm-sync runs can't race the map [codex]
    lp = trace.acquire_lock(zd, timeout=10.0, stale_after=180.0)
    try:
        mapping = _load_json(mapp, {})
        persist = lambda m: trace.write_json_atomic(mapp, m)  # noqa: E731 — incremental save
        try:
            mapping, n = pm_github.sync(cfg, board, mapping, persist=persist)
        except pm_github.GitHubError as e:
            trace.write_json_atomic(mapp, mapping)  # keep partial progress so a re-run resumes
            sys.stderr.write("pm-sync incomplete: %s (re-run `pm-sync` to resume)\n" % e)
            return 1
        trace.write_json_atomic(mapp, mapping)
        trace.append_row(zd, {"kind": "pm_synced", "project_url": cfg["url"], "items": n}, root)
    finally:
        trace.release_lock(lp)
    print("synced %d items -> %s" % (n, cfg["url"]))
    return 0


def cmd_pm_pull(args):
    """Reconcile PM-owned business edits from GitHub back into the trace (PM-wins for
    Priority/Risk; lifecycle Status is trace-owned and not imported). [L13 bidirectional]"""
    zd, root = _resolve(args)
    from lib import pm_github
    pmd = _pm_dir(zd)
    cfg = _load_json(os.path.join(pmd, "github.json"), None)
    if cfg is None:
        sys.stderr.write("no board config; run pm-init first.\n"); return 1
    mapping = _load_json(os.path.join(pmd, "github-map.json"), {})
    try:
        actions = pm_github.pull(cfg, _board(zd, root), mapping)
    except pm_github.GitHubError as e:
        sys.stderr.write("pm-pull failed: %s\n" % e); return 1
    if not actions:
        print("pm-pull: already in sync (no PM edits to import)"); return 0
    lp = trace.acquire_lock(zd)
    try:
        for a in actions:
            if a.get("conflict"):   # both sides changed -> record, don't auto-overwrite
                trace.append_row(zd, {"kind": "pm_conflict", "work_id": a["work_id"],
                                      "field": a["field"], "trace": a["from"], "github": a["to"]}, root)
            else:
                trace.append_row(zd, {"kind": "pm_field_changed", "work_id": a["work_id"],
                                      "field": a["field"], "value": a["to"]}, root)
    finally:
        trace.release_lock(lp)
    for a in actions:
        tag = "CONFLICT (recorded, not overwritten)" if a.get("conflict") else "imported"
        print("  %s: %s %s %s -> %s" % (tag, a["work_id"], a["field"], a["from"], a["to"]))
    imp = sum(1 for a in actions if not a.get("conflict"))
    con = len(actions) - imp
    print("pm-pull: imported %d PM edit(s); %d conflict(s) recorded" % (imp, con))
    return 0


def cmd_pm_mirror(args):
    """Mirror the board to vault/<slug>/backlog.md so GitHub, the trace and the vault stay in
    sync (the trace is the source of truth; this is a generated view). [L13 multi-way]"""
    zd, root = _resolve(args)
    slug = _slug(zd) or os.path.basename(root)
    b = _board(zd, root)
    out = ["# Backlog — %s" % slug, "",
           "_Generated from the Zaude trace (source of truth). Do not hand-edit._", "",
           "## Intake (Ziad's column)"]
    out += ["- **%s** %s" % (it["id"], it["title"]) for it in b["intake"]] or ["- _(empty)_"]
    out += ["", "## Backlog"]
    for wid, i in b["items"].items():
        if i["type"] == "feature":
            out.append("- **[Feature] %s** `%s` _<%s>_" % (i["title"], wid, i.get("status")))
            if i.get("story"):
                out.append("  - %s" % i["story"])
            for cw, ci in b["items"].items():
                if ci.get("parent") == wid:
                    out.append("    - [%s] `%s` %s" % (ci["type"], cw, ci["title"]))
    vd = os.path.join(root, "vault", slug)
    os.makedirs(os.path.join(vd, "memory"), exist_ok=True)
    bp = os.path.join(vd, "backlog.md")
    with open(bp, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")
    # ALSO sync a managed pointer into the project's memory index (GitHub↔trace↔vault↔memory)
    feats = [i for i in b["items"].values() if i["type"] == "feature"]
    entry = {"id": "backlog-state", "type": "project", "title": "%s backlog" % slug,
             "summary": "%d intake idea(s), %d feature(s); states: %s" % (
                 len(b["intake"]), len(feats),
                 ",".join(sorted({i.get("status") for i in feats})) or "-"),
             "source": "zaude-trace"}
    mi = os.path.join(vd, "memory", "memory-index.jsonl")
    kept = []
    try:
        with open(mi, "r", encoding="utf-8") as f:
            kept = [l for l in f if l.strip() and json.loads(l).get("id") != "backlog-state"]
    except Exception:
        pass
    with open(mi, "w", encoding="utf-8") as f:
        f.writelines(kept + [json.dumps(entry) + "\n"])
    print("mirrored board -> %s (+ memory index)" % os.path.relpath(bp, root))
    return 0


def cmd_version(args):
    home = os.path.expanduser("~")
    vdir = os.path.join(home, ".zaude", "kernel", "versions")
    versions = sorted(os.listdir(vdir)) if os.path.isdir(vdir) else []
    wired = os.path.isfile(os.path.join(home, ".zaude", "installed.json"))
    print("zaude kernel %s | installed: %s | wired into ~/.claude: %s"
          % (_kernel_version(), ",".join(versions) or "-", "yes" if wired else "no"))
    return 0


def cmd_package(args):
    """Assemble a clean, portable dist (no secrets) to ship to another PC / push to git. [DIST]"""
    from lib import dist
    try:
        r = dist.package(args.out)
    except ValueError as e:
        sys.stderr.write("package refused: %s\n" % e); return 1
    print("packaged %d files -> %s" % (r["files"], r["out_dir"]))
    print("  push to a git repo, or copy the folder to the other PC and run install.sh / install.ps1")
    return 0


def _git(args_list, token=None, cwd=None):
    import subprocess
    pre = ["git"]
    if token:
        pre += ["-c", "http.extraHeader=Authorization: Bearer " + token]  # ephemeral, not persisted
    return subprocess.run(pre + args_list, cwd=cwd, capture_output=True, text=True)


def cmd_update(args):
    """Update the kernel from a source (git URL or local dist path): pull new versions, bump CURRENT,
    regenerate, and re-wire ~/.claude if previously installed. Preserves secrets/state. [DIST]"""
    import argparse as _ap
    from lib import dist, generator
    home = os.path.expanduser("~")
    src = args.source
    if src.startswith("http"):
        # reject credential-bearing URLs — they'd persist a token in .src/.git/config [codex-HIGH]
        netloc = src.split("://", 1)[-1].split("/", 1)[0]
        if "@" in netloc:
            sys.stderr.write("refused: pass the URL WITHOUT embedded credentials; the token is read "
                             "from ~/.zaude/secrets.\n"); return 3
    if src.startswith("http") or src.startswith("git@"):
        srcdir = os.path.join(home, ".zaude", ".src")
        token = None
        if "github.com" in src:
            try:
                with open(os.path.join(home, ".zaude", "secrets", "github-pat"), "r", encoding="utf-8") as f:
                    token = f.read().strip()
            except Exception:
                token = None
        if os.path.isdir(os.path.join(srcdir, ".git")):
            r = _git(["-C", srcdir, "pull", "--ff-only"], token=token)
        else:
            import shutil as _sh
            _sh.rmtree(srcdir, ignore_errors=True)
            r = _git(["clone", "--depth", "1", src, srcdir], token=token)
        if r.returncode != 0:
            sys.stderr.write("update: git failed: %s\n" % (r.stderr or "")[-200:]); return 1
        copy_from = srcdir
    else:
        copy_from = os.path.abspath(os.path.expanduser(src))
        if not os.path.isdir(copy_from):
            sys.stderr.write("update: source not found: %s\n" % copy_from); return 1
    # validate the source is a real Zaude dist BEFORE overwriting live code [codex-HIGH: atomicity]
    try:
        src_cur = open(os.path.join(copy_from, "kernel", "CURRENT"), encoding="utf-8").read().strip()
    except Exception:
        src_cur = None
    if not (src_cur and os.path.isfile(os.path.join(copy_from, "bin", "zaude.py"))
            and os.path.isfile(os.path.join(copy_from, "kernel", "versions", src_cur, "cli.py"))):
        sys.stderr.write("refused: source isn't a valid Zaude dist (missing bin/zaude.py or "
                         "kernel/versions/<CURRENT>/cli.py) — not overwriting.\n"); return 3
    old = _kernel_version()
    # snapshot the live framework before overwriting, so a bad update is reversible
    import shutil as _sh
    snap = os.path.join(home, ".zaude", "restore-points", "pre-update-" + (old or "x"))
    for sub in ("bin", "policy", "kernel"):
        s = os.path.join(home, ".zaude", sub)
        if os.path.isdir(s):
            _sh.copytree(s, os.path.join(snap, sub), dirs_exist_ok=True)
    for sub in ("bin", "policy", "kernel"):
        s = os.path.join(copy_from, sub)
        if os.path.isdir(s):
            dst = os.path.join(home, ".zaude", sub)
            os.makedirs(dst, exist_ok=True)
            dist._copy_clean(s, dst)
    new = _kernel_version()
    generator.generate()
    rewired = False
    if os.path.isfile(os.path.join(home, ".zaude", "installed.json")):
        inst = _load_json(os.path.join(home, ".zaude", "installed.json"), {})
        cmd_install(_ap.Namespace(yes=True, force=True, prefix=inst.get("prefix", "z"), tag="update"))
        rewired = True
    print("updated kernel %s -> %s | regenerated%s"
          % (old, new, " + re-wired ~/.claude" if rewired else " (run `install --yes` to wire)"))
    return 0


def cmd_trace_verify(args):
    """Validate the signed trace: hash-chain + HMAC integrity + legal state replay. [L12]

    P4: after the ROOT trace, iterate every items/<id>/ sub-trace and verify each with the SAME
    routine (one shared key). ANY item failure -> rc 5 naming the item. A legacy project (no items/
    dir) verifies exactly as today."""
    from lib import board
    zd, root = _resolve(args)
    try:
        rows = trace.read_trace(zd, root, verify=True)
        cur = st.project_state(rows)
    except (trace.TraceCorrupt, trace.TraceForged, st.StateForged) as e:
        sys.stderr.write("TRACE INVALID (root): %s\n" % e); return 5
    item_ids = board.list_item_ids(zd, root)
    for wid in item_ids:
        d = board.item_dir(zd, wid)
        if d is None:
            sys.stderr.write("TRACE INVALID (item %s): invalid item id\n" % wid); return 5
        try:
            irows = trace.read_trace(d, root, verify=True)
            st.project_state(irows)
        except (trace.TraceCorrupt, trace.TraceForged, st.StateForged) as e:
            sys.stderr.write("TRACE INVALID (item %s): %s\n" % (wid, e)); return 5
    if item_ids:
        print("trace OK: root %d rows -> %s; %d item sub-trace(s) verified (chain + MAC + replay)"
              % (len(rows), cur, len(item_ids)))
    else:
        print("trace OK: %d rows, chain + MAC verified, state replay valid -> %s" % (len(rows), cur))
    return 0


def cmd_gen(args):
    """Generate slash-commands + agents + the hook block from policy.json into the STAGING dir.
    Never touches live ~/.claude. [L6]"""
    from lib import generator
    r = generator.generate()
    print("generated -> %s" % r["out_dir"])
    print("  %d commands, %d agents, %d files (policy_sha=%s)"
          % (r["commands"], r["agents"], r["files"], r["policy_sha"]))
    print("  review the staged files, then `zaude install --yes` to wire them into ~/.claude.")
    return 0


def cmd_gen_status(args):
    from lib import generator
    home = os.path.expanduser("~")
    man = os.path.join(home, ".zaude", "generated", "manifest.json")
    m = _load_json(man, None)
    if m is None:
        print("not generated yet — run `zaude gen`."); return 1
    cur = generator._sha(generator.load_policy())
    drift = cur != m.get("policy_sha")
    print("staged files: %d | policy_sha staged=%s current=%s | %s"
          % (len(m.get("files", [])), m.get("policy_sha"), cur,
             "DRIFT — re-run `zaude gen`" if drift else "up to date"))
    return 1 if drift else 0


def _snapshot_claude(tag):
    import shutil
    home = os.path.expanduser("~")
    rp = os.path.join(home, ".zaude", "restore-points", tag)
    os.makedirs(rp, exist_ok=True)
    for sub in ("agents", "commands"):
        src = os.path.join(home, ".claude", sub)
        if os.path.isdir(src):
            shutil.copytree(src, os.path.join(rp, "claude-" + sub), dirs_exist_ok=True)
    sj = os.path.join(home, ".claude", "settings.json")
    if os.path.isfile(sj):
        shutil.copyfile(sj, os.path.join(rp, "settings.json"))
    return rp


def _strict_json(path):
    """Load JSON, raising on a parse error. NEVER silently default — defaulting to {} on a parse
    error would let install WIPE existing settings/hooks. [codex]"""
    if not os.path.isfile(path):
        return None
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def cmd_install(args):
    """Wire the staged commands/agents/hook into the LIVE ~/.claude (snapshots first). MODIFIES the
    framework Deen uses daily — guarded by --yes. Commands install under a prefix (default 'z') so
    they don't clobber the existing /start /ship; only Zaude-owned files are overwritten (else
    --force). The hook is fail-open + per-project mode. Writes ~/.zaude/installed.json for a precise
    uninstall."""
    import shutil
    from lib import generator
    home = os.path.expanduser("~")
    gen = os.path.join(home, ".zaude", "generated")
    prefix = (args.prefix or "").strip()
    if not generator._NAME_RE.match(prefix):
        sys.stderr.write("refused: --prefix must be a non-empty safe token [A-Za-z0-9_-]\n"); return 3
    cmd_src, agent_src = os.path.join(gen, "commands"), os.path.join(gen, "agents")
    hbpath = os.path.join(gen, "hook-block.json")
    if not (os.path.isdir(cmd_src) and os.path.isfile(hbpath)):
        sys.stderr.write("refused: nothing staged — run `zaude gen` first.\n"); return 3
    try:
        hook_block = _strict_json(hbpath)
        assert isinstance(hook_block, dict) and hook_block and all(
            isinstance(b, dict) and b.get("hooks") for b in hook_block.values())
    except Exception as e:
        sys.stderr.write("refused: staged hook-block.json invalid (%s)\n" % e); return 3
    cmds = sorted(f for f in os.listdir(cmd_src) if f.endswith(".md"))
    agents = sorted(f for f in os.listdir(agent_src) if f.endswith(".md")) if os.path.isdir(agent_src) else []
    cdst, adst = os.path.join(home, ".claude", "commands"), os.path.join(home, ".claude", "agents")

    def owned(p):
        try:
            return generator.MARKER in open(p, encoding="utf-8").read()
        except Exception:
            return False
    collisions = [os.path.relpath(os.path.join(cdst, prefix + fn), home) for fn in cmds
                  if os.path.exists(os.path.join(cdst, prefix + fn)) and not owned(os.path.join(cdst, prefix + fn))]
    collisions += [os.path.relpath(os.path.join(adst, fn), home) for fn in agents
                   if os.path.exists(os.path.join(adst, fn)) and not owned(os.path.join(adst, fn))]
    # strict settings load — a parse error ABORTS (never wipe his hooks)
    sjp = os.path.join(home, ".claude", "settings.json")
    try:
        sj = _strict_json(sjp)
    except Exception as e:
        sys.stderr.write("refused: ~/.claude/settings.json is not valid JSON (%s) — fix it first; "
                         "install will not risk your hooks.\n" % e); return 3
    sj = sj if sj is not None else {}
    for _ev in hook_block:
        _arr = sj.get("hooks", {}).get(_ev)
        if _arr is not None and not isinstance(_arr, list):
            sys.stderr.write("refused: settings.json hooks.%s is not a list.\n" % _ev); return 3

    if not getattr(args, "yes", False):
        print("INSTALL PLAN (dry-run — re-run with --yes):")
        print("  snapshot ~/.claude first")
        print("  + %d slash commands -> ~/.claude/commands/%s<name>.md" % (len(cmds), prefix))
        print("  + %d capability agents -> ~/.claude/agents/" % len(agents))
        print("  + %d fail-open hook(s) -> settings.json (%s)" % (len(hook_block), ", ".join(hook_block)))
        if collisions:
            print("  !! %d NON-Zaude files would be overwritten (need --force):" % len(collisions))
            for c in collisions[:8]:
                print("       " + c)
        print("  reversible with `zaude uninstall` (manifest-driven).")
        return 2
    if collisions and not getattr(args, "force", False):
        sys.stderr.write("refused: %d non-Zaude files would be overwritten; re-run with --force.\n" % len(collisions))
        return 3

    rp = _snapshot_claude("install-" + (args.tag or "manual"))
    os.makedirs(cdst, exist_ok=True); os.makedirs(adst, exist_ok=True)
    installed = {"prefix": prefix, "commands": [], "agents": [], "hooks": hook_block}
    for fn in cmds:
        t = os.path.join(cdst, prefix + fn); shutil.copyfile(os.path.join(cmd_src, fn), t)
        installed["commands"].append(t)
    for fn in agents:
        t = os.path.join(adst, fn); shutil.copyfile(os.path.join(agent_src, fn), t)
        installed["agents"].append(t)
    for _ev, _block in hook_block.items():
        _arr = sj.setdefault("hooks", {}).setdefault(_ev, [])
        if _block not in _arr:   # exact-object idempotence — never substring-matches another hook
            _arr.append(_block)
    trace.write_json_atomic(sjp, sj)
    trace.write_json_atomic(os.path.join(home, ".zaude", "installed.json"), installed)
    print("installed %d commands (prefix '%s') + %d agents + hook. snapshot: %s"
          % (len(cmds), prefix, len(agents), rp))
    print("NEXT: onboard a pilot in SHADOW mode, watch hooklog.jsonl, then enforce.")
    return 0


def cmd_uninstall(args):
    """Reverse install using the recorded manifest (~/.zaude/installed.json): removes EXACTLY the
    files we wrote + the EXACT hook entry. Snapshots first. [codex: manifest-driven, exact match]"""
    home = os.path.expanduser("~")
    inst = _load_json(os.path.join(home, ".zaude", "installed.json"), None)
    if inst is None:
        sys.stderr.write("nothing recorded as installed (~/.zaude/installed.json missing).\n"); return 1
    rp = _snapshot_claude("uninstall-" + (args.tag or "manual"))
    removed = 0
    for t in inst.get("commands", []) + inst.get("agents", []):
        if os.path.isfile(t):
            os.remove(t); removed += 1
    sjp = os.path.join(home, ".claude", "settings.json")
    try:
        sj = _strict_json(sjp)
        parse_ok = True
    except Exception:
        sj, parse_ok = None, False
    if sj and isinstance(sj.get("hooks"), dict):
        blocks = inst.get("hooks") or ({"PreToolUse": inst.get("hook")} if inst.get("hook") else {})
        for _ev, _block in blocks.items():
            if isinstance(sj["hooks"].get(_ev), list):
                sj["hooks"][_ev] = [e for e in sj["hooks"][_ev] if e != _block]
        trace.write_json_atomic(sjp, sj)
    if not parse_ok and os.path.isfile(sjp):
        # couldn't parse settings -> couldn't remove the hook -> KEEP the manifest so a retry works
        sys.stderr.write("note: settings.json could not be parsed; the hook was left in place and "
                         "the manifest kept — fix settings.json and re-run `uninstall`.\n")
        print("removed %d files; hook NOT removed (see note). snapshot: %s" % (removed, rp))
        return 1
    os.remove(os.path.join(home, ".zaude", "installed.json"))
    print("uninstalled %d files + the Zaude hook. snapshot: %s" % (removed, rp))
    return 0


# Next legal lifecycle command for each state — lets a driver loop autonomously (run /next, do it,
# repeat) to DoD without hardcoding the sequence (finding #1). [L13/autonomous]
_NEXT_COMMAND = {
    "Intake": "/clarify", "Clarified": "/prioritize", "Prioritized": "/plan", "Planned": "/design",
    "Designed": "/classify-risk", "RiskClassified": "/approve", "Approved": "/implement",
    "Implemented": "/test", "Tested": "/review", "Reviewed": "/verify", "Verified": "/shippable",
    "Shippable": "/ship", "Released": "/close", "Closed": None,
}


def _next_command_for_flow(cur, flow):
    """PRESENTATION-ONLY flow-awareness for /next: the next legal command from `cur`, but for a
    non-build flow SKIP the n/a stages and stop at the flow's terminal. `_NEXT_COMMAND` itself is
    unchanged — this only walks it. A no-flow / build trace gives the IDENTICAL answer as before
    (build short-circuits to exactly today's logic). Returns (next_command, done)."""
    if flow == DEFAULT_FLOW:                       # build == today, byte-for-byte: no skipping
        return _NEXT_COMMAND.get(cur), cur in ("Released", "Closed")
    spec = FLOWS.get(flow, FLOWS[DEFAULT_FLOW])
    terminal = spec.get("terminal", "Released")
    applicable = spec.get("applicable", {})
    # Done when we've reached (or passed) the flow's terminal.
    if _state_index(cur) >= _state_index(terminal):
        return None, True
    # Walk the linear chain forward from `cur`; the next command is the one that LANDS on the next
    # applicable target (n/a targets are skipped in presentation), stopping at the terminal.
    s = cur
    while s is not None and _state_index(s) < _state_index(terminal):
        nxt = _NEXT_COMMAND.get(s)
        nxt_states = st.next_states(s)
        to = nxt_states[0] if nxt_states else None
        if to is None:
            return None, True
        if to in applicable or to == terminal:
            return nxt, False
        s = to
    return None, True


def cmd_next(args):
    """Autonomous helper (finding #1): print the next lifecycle command for the current state, or
    DoD when done — so a driver can loop until DoD without a hardcoded sequence. Read-only; exit 0.
    Flow-aware PRESENTATION: if a non-build flow is active in the trace it skips that flow's n/a
    stages when printing the next command (a no-flow trace is identical to today). [Approach B]
    (Low/medium-risk work may instead collapse the chain via /fast + /fast-ship or /flow.)"""
    zd, root = _resolve_active(args)
    proj = _projection_out(zd, root)
    cur = proj["current_state"]
    flow = active_flow(zd, root)
    nxt, done = _next_command_for_flow(cur, flow)
    out = {"current_state": cur, "next_command": nxt, "dod_reached": done,
           "risk_tier": proj.get("risk_tier"), "flow": flow}
    if getattr(args, "as_json", False):
        print(json.dumps(out))
        return 0
    if done:
        print("DoD path: state=%s (flow=%s) — run /dod to confirm done-with-evidence%s."
              % (cur, flow, "" if cur == "Closed" else ", then /close"))
    else:
        print("next: %s   (state=%s, flow=%s, risk=%s)"
              % (nxt, cur, flow, proj.get("risk_tier") or "unclassified"))
    return 0


def _read_json(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _redact_url(u):
    """Strip embedded credentials (user:pass@ / x-access-token:<tok>@) from a git URL before it is
    ever logged. Also redacts any such pattern that leaks into git stderr. [codex-HIGH]"""
    import re as _re
    try:
        return _re.sub(r"(://)[^/@\s]+@", r"\1<redacted>@", u or "")
    except Exception:
        return "<remote>"


def cmd_vault_sync(args):
    """Project the SIGNED TRACE into the human-readable vault: REGENERATE current-state.md (a
    snapshot stamped with a trace anchor) and APPEND trace-anchored, idempotent entries to
    decisions.md. The trace stays the source of truth; the vault is a derived projection. Reads
    the trace with verify=True, so a forged/corrupt trace fails closed here too. [vault upgrade]"""
    zd, root = _resolve_active(args)
    slug = _slug(_resolve(args)[0]) or os.path.basename(root)
    vd = os.path.join(root, "vault", slug)
    if not os.path.isdir(vd):
        sys.stderr.write("vault-sync: no vault/%s — run `zaude onboard` first\n" % slug)
        return 4
    # Hold the project lock so read-trace + the read-anchors/append on decisions.md is race-free
    # against a concurrent vault-sync or a trace-mutating command. [codex review HIGH]
    lp = trace.acquire_lock(zd)
    try:
        try:
            rows = trace.read_trace(zd, root, verify=True)   # verify=True -> forged trace fails closed
            proj = st.reduce(rows)
        except (trace.TraceCorrupt, trace.TraceForged, st.StateForged) as e:
            sys.stderr.write("vault-sync: refusing — trace integrity check failed (%s). "
                             "`zaude repair`/recover first; the vault is NOT updated.\n" % e)
            return 1
        head = trace._row_hash(rows[-1])[:12] if rows else trace.GENESIS
        res = vault.sync(vd, slug, rows, proj, _NEXT_COMMAND.get(proj.get("current_state")), head)
    finally:
        trace.release_lock(lp)
    for e in res["errors"]:
        sys.stderr.write("vault-sync: %s\n" % e)
    print("vault-sync: %s/current-state.md %s; %d decision(s) appended (trace anchor %s)"
          % (os.path.relpath(vd, root),
             "regenerated" if res["current_state_written"] else "FAILED", res["decisions_appended"], head))
    return 0 if (res["current_state_written"] and not res["errors"]) else 1


def cmd_vault_push(args):
    """#2 — sync the project vault to a SHARED GitHub repo. The vault gets its OWN git repo under
    vault/ (independent of the project code repo) so it can push to a dedicated vault remote, which
    matches the operator's existing dedicated-vault model. Best-effort + offline-safe: no remote
    configured -> advisory; any git failure -> reported, never crashes the kernel. The remote is
    persisted to .zaude/vault.json so subsequent pushes need no flag."""
    zd, root = _resolve(args)
    vault_dir = os.path.join(root, "vault")
    if not os.path.isdir(vault_dir):
        sys.stderr.write("vault: no vault/ dir (run /onboard first)\n")
        return 0
    cfg_path = os.path.join(zd, "vault.json")
    cfg = _read_json(cfg_path) or {}
    if not isinstance(cfg, dict):              # a non-object vault.json must not crash .get() [codex]
        cfg = {}
    remote = getattr(args, "remote", None) or cfg.get("remote")
    if not remote:
        print("vault: no remote configured — set one with: zaude vault-push --remote <git-url>")
        return 0
    branch = (cfg.get("branch") or "main")
    safe_remote = _redact_url(remote)   # the ONLY form of the remote that is ever printed

    def _git(*a, timeout=60):
        return subprocess.run(["git", "-C", vault_dir] + list(a),
                              capture_output=True, text=True, timeout=timeout)
    # EVERYTHING below is best-effort: any failure (incl. the config/gitignore writes) is reported
    # with a REDACTED remote and exits 0 — vault-push must NEVER crash the kernel. [codex]
    try:
        cfg["remote"] = remote
        trace.write_json_atomic(cfg_path, cfg)
        # Keep the PARENT project repo from tracking the nested vault git repo (git warns on
        # embedded repos / could stage a stray gitlink). Ignore the whole vault/ in the parent.
        gi = os.path.join(root, ".gitignore")
        body = ""
        if os.path.exists(gi):
            with open(gi, "r", encoding="utf-8") as f:
                body = f.read()
        if "vault/" not in body.split():
            with open(gi, "a", encoding="utf-8") as f:
                f.write(("\n" if body and not body.endswith("\n") else "") + "vault/\n")
        if not os.path.isdir(os.path.join(vault_dir, ".git")):
            _git("init", "-q")
            _git("checkout", "-q", "-B", branch)
        _git("remote", "remove", "origin")             # idempotent: reset the remote each push
        r = _git("remote", "add", "origin", remote)
        if r.returncode != 0:
            sys.stderr.write("vault: bad remote (%s)\n" % _redact_url((r.stderr or "").strip())[:160])
            return 0
        _git("add", "-A")
        _git("-c", "user.email=zaude@local", "-c", "user.name=zaude",
             "commit", "-q", "-m", "vault sync")        # no-op (rc!=0) when nothing changed — fine
        p = _git("push", "-u", "origin", "HEAD:%s" % branch, timeout=120)
        if p.returncode != 0:
            sys.stderr.write("vault: push failed (best-effort) — %s\n"
                             % _redact_url((p.stderr or "").strip())[:200])
            return 0
        print("vault: pushed %s -> %s (%s)"
              % (os.path.relpath(vault_dir, root), safe_remote, branch))
        return 0
    except Exception as e:
        sys.stderr.write("vault: push error (best-effort) — %s\n" % _redact_url(str(e))[:160])
        return 0


_CI_WORKFLOW = """\
# Auto-generated by host-once-zaude (finding #6). Runner: %(runs_on)s.
name: zaude-ci
on: [push, pull_request]
permissions:
  contents: read
jobs:
  test:
    runs-on: %(runs_on)s
    steps:
      - uses: actions/checkout@v4
      - name: Run Zaude kernel tests
        run: |
          cd kernel/versions/0.2.0 && python -m unittest discover -s tests
"""

_RUNNER_SETUP = """\
#!/usr/bin/env bash
# Auto-generated by host-once-zaude (finding #6) — set up a SELF-HOSTED GitHub Actions runner on
# this VPS. SECURITY: only use a self-hosted runner with a PRIVATE repo — a fork PR on a public
# repo can run untrusted code on this machine (GitHub's own guidance).
#
# Provide the time-limited registration token (expires ~1h) from:
#   Repo > Settings > Actions > Runners > New self-hosted runner.
# Pass it via the GITHUB_RUNNER_TOKEN env var (preferred — not in shell history) or as $1.
set -euo pipefail   # NOTE: no `set -x` — never echo the token
REPO_URL="%(repo_url)s"
RUNNER_TOKEN="${GITHUB_RUNNER_TOKEN:-${1:-}}"
[ -n "${RUNNER_TOKEN}" ] || { echo "usage: GITHUB_RUNNER_TOKEN=<token> ./runner-setup.sh   (or pass as \\$1)"; exit 2; }
# Discover the latest runner release at runtime (do not ship a stale pinned version).
RUNNER_VERSION="${RUNNER_VERSION:-$(curl -fsSL https://api.github.com/repos/actions/runner/releases/latest \\
  | grep -oE '"tag_name": *"v[0-9.]+"' | grep -oE '[0-9.]+' | head -1)}"
[ -n "${RUNNER_VERSION}" ] || { echo "could not discover runner version; set RUNNER_VERSION=x.y.z"; exit 1; }
mkdir -p ~/actions-runner && cd ~/actions-runner
TARBALL="actions-runner-linux-x64-${RUNNER_VERSION}.tar.gz"
curl -fsSL -o "${TARBALL}" \\
  "https://github.com/actions/runner/releases/download/v${RUNNER_VERSION}/${TARBALL}"
tar xzf "${TARBALL}"
./config.sh --url "${REPO_URL}" --token "${RUNNER_TOKEN}" --unattended --labels self-hosted
sudo ./svc.sh install && sudo ./svc.sh start
echo "self-hosted runner v${RUNNER_VERSION} installed + started for ${REPO_URL}"
"""


def cmd_runner(args):
    """#6 — emit CI for the project: a GitHub Actions workflow using either the default
    GitHub-hosted runner (--mode github) or a self-hosted runner on a VPS (--mode self-hosted),
    plus, for self-hosted, a runner-install script to run ON the VPS. Generates artifacts only
    (Zaude never SSHes anywhere) — the operator runs the script. Always exits 0."""
    zd, root = _resolve(args)
    mode = getattr(args, "mode", "github") or "github"
    runs_on = "self-hosted" if mode == "self-hosted" else "ubuntu-latest"
    try:                                   # emit-only; any FS error reports + exits 0 (never crash)
        wf_dir = os.path.join(root, ".github", "workflows")
        os.makedirs(wf_dir, exist_ok=True)
        wf_path = os.path.join(wf_dir, "zaude-ci.yml")
        with open(wf_path, "w", encoding="utf-8") as f:
            f.write(_CI_WORKFLOW % {"runs_on": runs_on})
        written = [os.path.relpath(wf_path, root)]
        if mode == "self-hosted":
            repo_url = getattr(args, "repo_url", None) or "https://github.com/<owner>/<repo>"
            setup_path = os.path.join(root, ".github", "runner-setup.sh")
            with open(setup_path, "w", encoding="utf-8") as f:
                f.write(_RUNNER_SETUP % {"repo_url": repo_url})
            try:
                os.chmod(setup_path, 0o755)
            except Exception:
                pass
            written.append(os.path.relpath(setup_path, root))
    except Exception as e:
        sys.stderr.write("runner: emit failed (%s)\n" % str(e)[:120])
        return 0
    print("runner: emitted %s (runs-on: %s)" % (", ".join(written), runs_on))
    if mode == "self-hosted":
        print("SECURITY: use a self-hosted runner ONLY with a PRIVATE repo (a fork PR on a public "
              "repo can run untrusted code on the VPS).")
        print("next: on the VPS run  GITHUB_RUNNER_TOKEN=<token> bash .github/runner-setup.sh  "
              "(token from Repo > Settings > Actions > Runners > New self-hosted runner; ~1h TTL).")
    return 0


def cmd_persona(args):
    """OPERATOR-LEARNING persona — the distilled 'decide as the operator would' profile that
    autonomous mode loads FIRST. Read by default; light-write via --observe/--promote/--forget.
    Always exits 0 (advisory; never gates). [operator-learning layer]"""
    zd, root = _resolve(args)
    if getattr(args, "observe", None):
        s = persona.observe(zd, getattr(args, "kind", "preference") or "preference",
                            args.observe, source="operator")
        print("persona: signal recorded (%s)" % s["kind"])
        return 0
    if getattr(args, "promote", None):
        b = persona.promote(zd, getattr(args, "category", "preference") or "preference",
                            args.promote, source="operator")
        reinf = int(b.get("reinforcement", 1))
        if b.get("drift"):
            print("persona: ! possible preference drift — conflicts with: %s"
                  % "; ".join(b.get("conflicts", [])))
        print("persona: belief %s — %s (x%d)"
              % (b.get("id"), "CONFIRMED" if reinf >= persona.PROMOTE_MIN else "tentative", reinf))
        return 0
    if getattr(args, "forget", None):
        ok = persona.forget(zd, args.forget)
        print("persona: %s %s" % ("forgot" if ok else "no such belief", args.forget))
        return 0
    if getattr(args, "as_json", False):
        print(json.dumps({"brief": persona.brief(zd), "beliefs": persona.beliefs(zd)}))
        return 0
    b = persona.brief(zd)
    print(b if b else "persona: still learning — no confirmed beliefs yet. Record one with "
          "`zaude persona --promote \"...\" --category preference|rule|risk_posture`.")
    return 0


def cmd_remember(args):
    """COLLECTIVE MEMORY — append a lesson/fact/decision (redacted, operator-private). Exit 0."""
    zd, root = _resolve(args)
    tags = [t.strip() for t in (getattr(args, "tags", "") or "").split(",") if t.strip()]
    r = memory.remember(zd, args.text, tags=tags, source="operator")
    if r["text"].strip():
        print("remembered: %s%s" % (r["text"][:80], "…" if len(r["text"]) > 80 else ""))
    else:
        print("remember: empty — nothing stored")
    return 0


def cmd_recall(args):
    """COLLECTIVE MEMORY — retrieve the most relevant entries for a query (TF-IDF). Read-only. Exit 0."""
    zd, root = _resolve(args)
    try:
        k = max(1, int(getattr(args, "k", 5) or 5))
    except Exception:
        k = 5
    hits = memory.recall(zd, args.query, k=k)
    if getattr(args, "as_json", False):
        print(json.dumps(hits))
        return 0
    if not hits:
        print("recall: nothing relevant (%d entries stored)." % memory.count(zd))
        return 0
    for h in hits:
        tg = ("  [%s]" % ",".join(h["tags"])) if h.get("tags") else ""
        print("- (%.3f) %s%s" % (h["score"], h["text"][:120], tg))
    return 0


def cmd_route(args):
    """INTENT DETECTION — given a natural-language request, return the best-matching Zaude command
    + a safety mode (auto/propose/confirm/ambiguous). Read-only: it SUGGESTS; the routed command
    records its own transition when actually run. The driver reads `mode` to decide whether to
    auto-run (safe), confirm (destructive), or show options (ambiguous). Always exits 0."""
    zd, root = _resolve(args)
    try:
        cur = _projection_out(zd, root).get("current_state")
    except Exception:
        cur = None
    res = router.route(args.text, cur)
    if getattr(args, "as_json", False):
        print(json.dumps(res))
        return 0
    if not res.get("command"):
        print("route: no clear command — try /status or /next, or rephrase.")
        return 0
    print("route: /%s  (mode=%s, confidence=%.2f)" % (res["command"], res["mode"], res["confidence"]))
    if res.get("blocked_by"):
        print("  blocked: " + "; ".join(res["blocked_by"]))
    if res.get("alternates"):
        print("  alternates: " + ", ".join("/%s(%.2f)" % (a["command"], a["confidence"])
                                           for a in res["alternates"]))
    if res["mode"] == "confirm":
        print("  ! destructive — confirm before running.")
    elif res["mode"] == "ambiguous":
        print("  ambiguous — pick an alternate or rephrase.")
    return 0


def cmd_status(args):
    zd, root = _resolve_active(args)
    print(json.dumps(_projection_out(zd, root), indent=2))
    return 0


def cmd_repair(args):
    from lib import board
    zd, root = _resolve_active(args)
    try:
        rows = trace.read_trace(zd, root, verify=True)
        cur = st.project_state(rows)
    except trace.TraceCorrupt as e:
        sys.stderr.write("HALT: %s — trace corrupt; manual recovery.\n" % e); return 5
    except trace.TraceForged as e:
        sys.stderr.write("HALT: %s — trace TAMPERED; manual review (the chain/MAC failed).\n" % e); return 5
    except st.StateForged as e:
        sys.stderr.write("HALT: %s — forged transition; manual review.\n" % e); return 5
    _refresh_state(zd, root)
    # P4: when an item is ACTIVE, zd is the item sub-trace dir (!= root .zaude). _refresh_state above
    # only rebuilt the ITEM's state.json — also refresh the ROOT state cache so it isn't left stale.
    # For legacy/no-item projects root_zd == zd, so this is a harmless rebuild of the same dir.
    root_zd = _resolve(args)[0]
    if root_zd != zd:
        try:
            _refresh_state(root_zd, root)
        except Exception as e:
            sys.stderr.write("note: item state rebuilt; root state refresh failed (%s)\n" % e)
    # P4: when a parallel board exists, also rebuild board.json (a DERIVED cache, like state.json) from
    # the signed sub-traces. No items/ dir -> no-op (legacy projects are untouched). Never fatal.
    if os.path.isdir(board.items_root(root_zd)):
        try:
            idx = board.rebuild_board_index(root_zd, root)
            print("repaired: state.json rebuilt from %d rows -> %s; board index rebuilt (%d item(s))"
                  % (len(rows), cur, len(idx["items"])))
            return 0
        except Exception as e:
            sys.stderr.write("note: state.json rebuilt; board index rebuild failed (%s)\n" % e)
    print("repaired: state.json rebuilt from %d rows -> %s" % (len(rows), cur))
    return 0


def cmd_scan_markers(args):
    """PREFLIGHT audit for the fail-closed marker behavior: walk a tree and report every
    .zaude/project.json and how the hook would treat it — onboarded / BROKEN (would fail closed) /
    foreign (parses but not a valid claim here -> fails open). Run this before relying on
    fail-closed so a stray or corrupt marker can't surprise you. Read-only. [codex co-plan #3]"""
    base = paths._real(args.path or os.getcwd())
    skip = {".git", "node_modules", "__pycache__", ".hg", ".svn", ".venv", "venv", "dist"}
    found = broken = 0
    for dp, dns, fns in os.walk(base):
        dns[:] = [d for d in dns if d not in skip]
        if os.path.basename(dp) == ".zaude" and "project.json" in fns:
            d = os.path.dirname(dp)
            found += 1
            m = paths._load_marker(d)
            if isinstance(m, dict):
                print("ok       %s  [%s]" % (d, m.get("enforcement_mode")))
            elif m is None:
                print("foreign  %s  (parses but not a valid marker for this dir -> fail OPEN)" % d)
            else:
                broken += 1
                print("BROKEN   %s  (%s -> would FAIL CLOSED)" % (d, m.reason))
    print("\n%d marker(s) under %s; %d would FAIL CLOSED." % (found, base, broken))
    if broken:
        print("Fix each BROKEN: re-onboard (`zaude onboard`), restore the file, or — if it is not "
              "a Zaude project — delete/rename .zaude/project.json. ZAUDE_DISABLE=1 bypasses all.")
    return 1 if broken else 0


def cmd_doctor(args):
    from lib import board
    zd, root = _resolve(args)
    issues = []
    try:
        rows = trace.read_trace(zd, root, verify=True)
        st.reduce(rows)
    except Exception as e:
        issues.append("trace: %s" % e)
    # P4: also verify each item sub-trace (one shared key). A bad item is a real issue naming it; a
    # legacy project (no items/ dir) adds nothing -> identical output to today.
    for wid in board.list_item_ids(zd, root):
        d = board.item_dir(zd, wid)
        if d is None:
            issues.append("trace (item %s): invalid item id" % wid); continue
        try:
            st.reduce(trace.read_trace(d, root, verify=True))
        except Exception as e:
            issues.append("trace (item %s): %s" % (wid, e))
    if _kernel_version() != _project_kernel_version(zd):
        issues.append("kernel_version drift: project=%s current=%s"
                      % (_project_kernel_version(zd), _kernel_version()))
    # codex is best-effort: mere ABSENCE is advisory (never an issue / never flips the exit code),
    # but a MISCONFIGURED token (symlink / wrong location) IS a real issue worth flagging.
    if codex.token_misconfigured():
        issues.append("codex token ~/.zaude/secrets/codex is unsafe (symlink/wrong location)")
    cx = codex.probe()
    print("DOCTOR: codex %s (%s)%s" % (cx["status"], cx.get("detail", ""),
          "" if cx["status"] == codex.READY else " — reviews continue without it"))
    # required agents: ADVISORY only (never an issue / never flips the exit code — a fresh machine
    # legitimately has none, and installing them is the operator's job). Visibility for #4.1.
    ag = agents.check(root)
    if ag["missing"]:
        print("DOCTOR: agents %d/%d required present — MISSING: %s (install as "
              "~/.claude/agents/<name>.md; commands that invoke them will degrade)"
              % (len(ag["present"]), len(ag["required"]), ", ".join(ag["missing"])))
    else:
        print("DOCTOR: agents %d/%d required present." % (len(ag["present"]), len(ag["required"])))
    # PM board staleness — ADVISORY only (offline-safe; pushing is the operator's /pm-sync). #3.1
    try:
        n_stale = _pm_unsynced(trace.read_trace(zd, root, verify=True))
        if n_stale:
            print("DOCTOR: PM board STALE — %d change(s) since last /pm-sync (run /pm-sync)." % n_stale)
    except Exception:
        pass
    if issues:
        print("DOCTOR: %d issue(s):" % len(issues))
        for i in issues:
            print("  - " + i)
        return 1
    print("DOCTOR: ok")
    return 0


def cmd_agents(args):
    """Read-only required-agent presence report. Always exits 0 — advisory, like /codex (a missing
    agent is the operator's to install, never a kernel failure). [L7/agent-reliability #4.1]"""
    zd, root = _resolve(args)
    ag = agents.check(root)
    if getattr(args, "as_json", False):
        ag = dict(ag,
                  guidance=[{"name": n, "role": r, "source": s, "slug": g}
                            for (n, r, s, g) in agents.guidance(ag["missing"])],
                  sources=[{"key": k, "repo": repo, "why": why, "codex": cx, "caveat": cav}
                           for (k, repo, why, cx, cav) in agents.SOURCES])
        print(json.dumps(ag))
        return 0
    print("required agents: %d (%d total installed)" % (len(ag["required"]), ag["installed_total"]))
    print("  present: %s" % (", ".join(ag["present"]) or "(none)"))
    print("  MISSING: %s" % (", ".join(ag["missing"]) or "(none)"))
    if ag["missing"]:
        print("\nwhere to get the missing ones (market-scanned, ranked; verify the prompt + pin a "
              "commit before trusting — Zaude never auto-installs):")
        for name, role, source, slug in agents.guidance(ag["missing"]):
            extra = ("" if slug == name else "  [upstream slug: %s]" % slug)
            print("  - %-22s %s  <- %s%s" % (name, role, source, extra))
        print("\n  sources, ranked by tradeoff:")
        for k, repo, why, cx, caveat in agents.SOURCES:
            print("   %d. %-42s %s\n      strength: %s\n      caveat:   %s"
                  % (agents.SOURCES.index((k, repo, why, cx, caveat)) + 1, repo,
                     "(Claude+Codex)" if cx else "(Claude only)", why, caveat))
        print("\n  install (top source): Claude Code: %s" % agents.INSTALL_CMDS["claude"])
        print("                        Codex CLI:   %s" % agents.INSTALL_CMDS["codex"])
        print("  place each as ~/.claude/agents/<name>.md (or <project>/.claude/agents/).")
        print("  note: the review panel runs Claude lenses (Opus 4.8, #1 SWE-bench Pro) and pairs "
              "them with BEST-EFFORT Codex (GPT-5.5, #1 Terminal-Bench) when available — the "
              "benchmark-best harness combo of 2026.")
    return 0


def cmd_codex(args):
    """Read-only codex status (availability + token + retry window). Always exits 0 — it is the
    codex analog of /status & /doctor, not a gate. [L13/graceful-codex]"""
    zd, root = _resolve(args)
    d = codex.read_status(zd)
    if getattr(args, "probe", False) or not d.get("last_probe"):
        pr = codex.probe()
        d["last_probe"] = pr
        codex.write_status(zd, d)
    else:
        pr = d["last_probe"]
    retry = d.get("retry") or {}
    tok = ("configured" if codex.have_token() else
           ("MISCONFIGURED" if codex.token_misconfigured() else "none"))
    if getattr(args, "as_json", False):
        print(json.dumps({"status": pr.get("status"), "version": pr.get("version"),
                          "auth_source": pr.get("auth_source"), "detail": pr.get("detail"),
                          "token": tok, "retry": retry}))
        return 0
    print("codex: %s (%s)" % (pr.get("status"), pr.get("detail") or ""))
    print("token: %s" % tok)
    print("retry: %s" % ("blocked reason=%s retry_at=%s" % (retry.get("reason"), retry.get("retry_at"))
                         if retry.get("blocked") else "none"))
    if pr.get("status") != codex.READY:
        print("hint: run `codex login`, or drop a token at ~/.zaude/secrets/codex (or set "
              "ZAUDE_CODEX_TOKEN). Codex is best-effort — reviews proceed without it.")
    return 0


def cmd_opencode(args):
    """Read-only OpenCode status (availability + retry window) for the third best-effort review
    seat. Always exits 0 — like /codex, it's a status view, never a gate. [graceful external reviewers]"""
    zd, root = _resolve(args)
    d = opencode.read_status(zd)
    if getattr(args, "probe", False) or not d.get("last_probe"):
        pr = opencode.probe()
        d["last_probe"] = pr
        opencode.write_status(zd, d)
    else:
        pr = d["last_probe"]
    retry = d.get("retry") or {}
    if getattr(args, "as_json", False):
        print(json.dumps({"status": pr.get("status"), "version": pr.get("version"),
                          "detail": pr.get("detail"), "retry": retry}))
        return 0
    print("opencode: %s (%s)" % (pr.get("status"), pr.get("detail") or ""))
    print("retry: %s" % ("blocked reason=%s retry_at=%s" % (retry.get("reason"), retry.get("retry_at"))
                         if retry.get("blocked") else "none"))
    if pr.get("status") != opencode.READY:
        print("hint: install OpenCode and run `opencode auth login` to configure a provider "
              "(it can run Gemini/GPT/local models). Best-effort — reviews proceed without it.")
    return 0


def cmd_kimi(args):
    """Read-only Kimi status (availability + retry window) for the fourth best-effort review seat
    (Moonshot, kimi-for-coding). Always exits 0 — like /codex & /opencode, a status view, never a
    gate. [graceful external reviewers]"""
    zd, root = _resolve(args)
    d = kimi.read_status(zd)
    if getattr(args, "probe", False) or not d.get("last_probe"):
        pr = kimi.probe()
        d["last_probe"] = pr
        kimi.write_status(zd, d)
    else:
        pr = d["last_probe"]
    retry = d.get("retry") or {}
    if getattr(args, "as_json", False):
        print(json.dumps({"status": pr.get("status"), "version": pr.get("version"),
                          "detail": pr.get("detail"), "retry": retry}))
        return 0
    print("kimi: %s (%s)" % (pr.get("status"), pr.get("detail") or ""))
    print("retry: %s" % ("blocked reason=%s retry_at=%s" % (retry.get("reason"), retry.get("retry_at"))
                         if retry.get("blocked") else "none"))
    if pr.get("status") != kimi.READY:
        print("hint: install Kimi (https://code.kimi.com) and run `kimi login` to authenticate. "
              "Best-effort, model-diverse — reviews proceed without it.")
    return 0


def cmd_glm(args):
    """Read-only GLM status (availability + token + retry window) for the fifth best-effort review
    seat (Zhipu/z.ai GLM, run via the claude-code drop-in). Always exits 0 — like /codex, /opencode &
    /kimi, a status view, never a gate. [graceful external reviewers]"""
    zd, root = _resolve(args)
    d = glm.read_status(zd)
    if getattr(args, "probe", False) or not d.get("last_probe"):
        pr = glm.probe()
        d["last_probe"] = pr
        glm.write_status(zd, d)
    else:
        pr = d["last_probe"]
    retry = d.get("retry") or {}
    tok = ("configured" if glm.have_token() else
           ("MISCONFIGURED" if glm.token_misconfigured() else "none"))
    if getattr(args, "as_json", False):
        print(json.dumps({"status": pr.get("status"), "version": pr.get("version"),
                          "detail": pr.get("detail"), "token": tok, "retry": retry}))
        return 0
    print("glm: %s (%s)" % (pr.get("status"), pr.get("detail") or ""))
    print("token: %s" % tok)
    print("retry: %s" % ("blocked reason=%s retry_at=%s" % (retry.get("reason"), retry.get("retry_at"))
                         if retry.get("blocked") else "none"))
    if pr.get("status") != glm.READY:
        print("hint: subscribe to the z.ai GLM Coding Plan, drop the API key at ~/.zaude/secrets/zai "
              "(or set ZAI_API_KEY), and ensure the `claude-glm` runner is on PATH. Best-effort, "
              "model-diverse — reviews proceed without it.")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="zaude")
    p.add_argument("--path", default=None)
    # P4: a global override so any LIFECYCLE/FLOW command can target a specific work item's sub-trace
    # instead of the active pointer (e.g. `zaude --item ZA-2026-00001 status`). Ignored by PM/board
    # commands (they resolve the ROOT). [P4]
    p.add_argument("--item", default=None, help="target a specific work item's sub-trace "
                   "(.zaude/items/<id>/) for a lifecycle/flow command, overriding the active pointer")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("init"); sp.add_argument("--text", required=True)
    sp.add_argument("--mode", choices=("shadow", "enforce"), default="enforce")
    sp.add_argument("--force", action="store_true"); sp.set_defaults(fn=cmd_init)

    sp = sub.add_parser("clarify"); sp.add_argument("--acceptance", required=True)
    sp.set_defaults(fn=_simple("Intake", "Clarified", "/clarify", "requirements.json",
                    lambda a: [{"req_id": "REQ-1", "acceptance": a.acceptance}]))

    sp = sub.add_parser("prioritize"); sp.add_argument("--decision", required=True)
    sp.set_defaults(fn=_simple("Clarified", "Prioritized", "/prioritize", "priority.json",
                    lambda a: {"decision": a.decision},
                    extra_rows_fn=lambda a: [{"kind": "decision", "what": "priority",
                                              "text": a.decision}]))

    sp = sub.add_parser("plan"); sp.add_argument("--steps", required=True)
    sp.set_defaults(fn=_simple("Prioritized", "Planned", "/plan", "plan.json",
                    lambda a: {"ordered_steps": a.steps.split(",")}))

    sp = sub.add_parser("design"); sp.add_argument("--approach", required=True)
    sp.add_argument("--decision", required=True)
    sp.set_defaults(fn=_simple("Planned", "Designed", "/design", "design.json",
                    lambda a: {"approach": a.approach, "decision_id": a.decision, "alternatives": []},
                    extra_rows_fn=lambda a: [{"kind": "decision", "what": "design",
                                              "text": a.approach, "decision_id": a.decision}]))

    sp = sub.add_parser("classify-risk"); sp.add_argument("--tier", required=True)
    sp.set_defaults(fn=cmd_classify_risk)

    sp = sub.add_parser("fast"); sp.add_argument("--note", required=True)
    sp.add_argument("--tier", default="T1"); sp.set_defaults(fn=cmd_fast)

    sp = sub.add_parser("fast-ship"); sp.add_argument("--tested-cmd", dest="tested_cmd", default="tests")
    sp.add_argument("--tested-exit", dest="tested_exit", required=True)
    sp.add_argument("--deploy-id", dest="deploy_id", default="d1"); sp.set_defaults(fn=cmd_fast_ship)

    # task-typed adaptive flows (Approach B): /flow opens, /flow-finish closes. Mirrors fast/fast-ship.
    sp = sub.add_parser("flow"); sp.add_argument("--type", required=True)
    sp.add_argument("--note", required=True); sp.add_argument("--tier", default="T1")
    sp.set_defaults(fn=cmd_flow)

    sp = sub.add_parser("flow-finish"); sp.add_argument("--type", required=True)
    sp.add_argument("--tested-cmd", dest="tested_cmd", default="tests")
    # FIX 1 (HIGH): no silent-pass default. Default None (NOT "0") so a RELEASE flow (build/bugfix)
    # that OMITS --tested-exit is REFUSED at the evidence gate instead of silently shipping with a
    # phantom exit 0. Reviewed-terminal flows (audit/research/grooming) never read it, so it stays
    # optional for them (a blanket argparse required=True would wrongly break those + the unknown-type
    # refusal path). cmd_flow_finish enforces presence only on the release branch.
    sp.add_argument("--tested-exit", dest="tested_exit", default=None)
    sp.add_argument("--deploy-id", dest="deploy_id", default="d1")
    sp.set_defaults(fn=cmd_flow_finish)

    sp = sub.add_parser("approve"); sp.add_argument("--by", required=True)
    sp.add_argument("--scope", default="work")
    sp.set_defaults(fn=_simple("RiskClassified", "Approved", "/approve", "approval.json",
                    lambda a: {"by": a.by, "scope": a.scope}))

    sp = sub.add_parser("implement")
    sp.set_defaults(fn=_simple("Approved", "Implemented", "/implement", "impl.json",
                    lambda a: {"note": "implementation in progress"}))

    sp = sub.add_parser("test"); sp.add_argument("--cmd")
    sp.add_argument("--exit", type=int)
    sp.add_argument("--run", help="kernel-executed: run this command here and record the REAL exit")
    sp.add_argument("--timeout", type=int, default=1200)
    sp.add_argument("--allow-fail", dest="allow_fail",
                    help="record a non-zero exit anyway, with this explicit reason (logged)")
    sp.set_defaults(fn=cmd_test)

    sp = sub.add_parser("review"); sp.add_argument("--summary", default="")
    sp.add_argument("--unresolved", default="0")
    sp.add_argument("--codex", choices=("auto", "on", "off", "never"), default="auto")
    sp.add_argument("--codex-verdict", dest="codex_verdict",
                    choices=("pass", "concerns", "fail"), default=None)
    sp.add_argument("--codex-summary", dest="codex_summary", default="")
    sp.add_argument("--codex-error", dest="codex_error", default=None,
                    help="codex's error output when it FAILED (quota/rate-limit/auth). Arms the "
                         "no-credit backoff so codex auto-resumes when the reset window passes.")
    sp.add_argument("--codex-retry-at", dest="codex_retry_at", default=None,
                    help="explicit retry time (epoch seconds or ISO-8601) for a codex no-credit "
                         "backoff; overrides any reset hint parsed from --codex-error.")
    # third best-effort, model-diverse seat: OpenCode (provider-agnostic). Same contract as codex.
    sp.add_argument("--opencode", choices=("auto", "on", "off", "never"), default="auto")
    sp.add_argument("--opencode-verdict", dest="opencode_verdict",
                    choices=("pass", "concerns", "fail"), default=None)
    sp.add_argument("--opencode-summary", dest="opencode_summary", default="")
    sp.add_argument("--opencode-error", dest="opencode_error", default=None,
                    help="opencode's error output when it FAILED. Arms the no-credit backoff so it "
                         "auto-resumes when the reset window passes.")
    sp.add_argument("--opencode-retry-at", dest="opencode_retry_at", default=None,
                    help="explicit retry time (epoch seconds or ISO-8601) for an opencode no-credit "
                         "backoff; overrides any reset hint parsed from --opencode-error.")
    # fourth best-effort, model-diverse seat: Kimi (Moonshot, kimi-for-coding). Same contract as codex.
    sp.add_argument("--kimi", choices=("auto", "on", "off", "never"), default="auto")
    sp.add_argument("--kimi-verdict", dest="kimi_verdict",
                    choices=("pass", "concerns", "fail"), default=None)
    sp.add_argument("--kimi-summary", dest="kimi_summary", default="")
    sp.add_argument("--kimi-error", dest="kimi_error", default=None,
                    help="kimi's error output when it FAILED. Arms the no-credit backoff so it "
                         "auto-resumes when the reset window passes.")
    sp.add_argument("--kimi-retry-at", dest="kimi_retry_at", default=None,
                    help="explicit retry time (epoch seconds or ISO-8601) for a kimi no-credit "
                         "backoff; overrides any reset hint parsed from --kimi-error.")
    # fifth best-effort, model-diverse seat: GLM (Zhipu/z.ai, run via the claude-code drop-in). Same
    # contract as codex.
    sp.add_argument("--glm", choices=("auto", "on", "off", "never"), default="auto")
    sp.add_argument("--glm-verdict", dest="glm_verdict",
                    choices=("pass", "concerns", "fail"), default=None)
    sp.add_argument("--glm-summary", dest="glm_summary", default="")
    sp.add_argument("--glm-error", dest="glm_error", default=None,
                    help="glm's error output when it FAILED. Arms the no-credit backoff so it "
                         "auto-resumes when the reset window passes.")
    sp.add_argument("--glm-retry-at", dest="glm_retry_at", default=None,
                    help="explicit retry time (epoch seconds or ISO-8601) for a glm no-credit "
                         "backoff; overrides any reset hint parsed from --glm-error.")
    # PANEL-ENFORCEMENT acks: at T3/T4 a CLEAN /review refuses if a model-diverse seat was AVAILABLE
    # (or turned off) yet skipped without acknowledgement. Record a DELIBERATE skip with the reason.
    sp.add_argument("--skip-codex-ack", dest="skip_codex_ack", default=None,
                    help="acknowledge a deliberate codex skip on a CLEAN high-risk review (the "
                         "reason). Without it, a clean T3/T4 /review refuses when codex was "
                         "available/off but not run. Best-effort seat — still spawns nothing.")
    sp.add_argument("--skip-opencode-ack", dest="skip_opencode_ack", default=None,
                    help="acknowledge a deliberate opencode skip on a CLEAN high-risk review (the "
                         "reason). Without it, a clean T3/T4 /review refuses when opencode was "
                         "available/off but not run. Best-effort seat — still spawns nothing.")
    sp.add_argument("--skip-kimi-ack", dest="skip_kimi_ack", default=None,
                    help="acknowledge a deliberate kimi skip on a CLEAN high-risk review (the "
                         "reason). Without it, a clean T3/T4 /review refuses when kimi was "
                         "available/off but not run. Best-effort seat — still spawns nothing.")
    sp.add_argument("--skip-glm-ack", dest="skip_glm_ack", default=None,
                    help="acknowledge a deliberate glm skip on a CLEAN high-risk review (the "
                         "reason). Without it, a clean T3/T4 /review refuses when glm was "
                         "available/off but not run. Best-effort seat — still spawns nothing.")
    sp.set_defaults(fn=cmd_review)

    sp = sub.add_parser("verify"); sp.add_argument("--built", default="ok")
    sp.add_argument("--health", default="ok"); sp.add_argument("--probe", default="ok")
    sp.set_defaults(fn=cmd_verify)

    sp = sub.add_parser("shippable")
    sp.set_defaults(fn=_simple("Verified", "Shippable", "/shippable", "shippable.json",
                    lambda a: {"all_gates": "green"}))

    sp = sub.add_parser("ship"); sp.add_argument("--deploy-id", default="d1")
    sp.add_argument("--rollback", default="revert"); sp.set_defaults(fn=cmd_ship)

    sp = sub.add_parser("close")
    sp.set_defaults(fn=_simple("Released", "Closed", "/close", "handoff.json",
                    lambda a: {"closed": True}))

    sp = sub.add_parser("waive"); sp.add_argument("--gate", required=True)
    sp.add_argument("--reason", required=True); sp.add_argument("--by", required=True)
    sp.set_defaults(fn=cmd_waive)

    sp = sub.add_parser("onboard"); sp.add_argument("--slug", required=True)
    sp.add_argument("--text", required=True); sp.add_argument("--stack", default="unknown")
    # default=None so a routine re-onboard WITHOUT --mode can never silently flip a
    # deliberately-shadow project to enforce; fresh onboards default to enforce in cmd_onboard.
    sp.add_argument("--mode", choices=("shadow", "enforce"), default=None)
    sp.set_defaults(fn=cmd_onboard)

    sp = sub.add_parser("pm-add"); sp.add_argument("--note", required=True)
    sp.set_defaults(fn=cmd_pm_add)

    sp = sub.add_parser("promote"); sp.add_argument("--intake", required=True)
    sp.add_argument("--title", required=True); sp.add_argument("--story", required=True)
    sp.add_argument("--ac", default=""); sp.add_argument("--tasks", default="")
    sp.add_argument("--bugs", default=""); sp.add_argument("--priority", default="P2")
    sp.add_argument("--risk", default="Medium"); sp.set_defaults(fn=cmd_promote)

    sp = sub.add_parser("pm-move"); sp.add_argument("--work-id", dest="work_id", required=True)
    sp.add_argument("--to", required=True); sp.set_defaults(fn=cmd_pm_move)

    sub.add_parser("board").set_defaults(fn=cmd_board)

    sp = sub.add_parser("pm-init"); sp.add_argument("--login", required=True)
    sp.add_argument("--repo", required=True)
    sp.add_argument("--title", default="Zaude — Product Backlog"); sp.set_defaults(fn=cmd_pm_init)

    sp = sub.add_parser("pm-sync"); sp.add_argument("--login", default=None)
    sp.add_argument("--repo", default=None); sp.add_argument("--title", default=None)
    sp.set_defaults(fn=cmd_pm_sync)

    sub.add_parser("pm-mirror").set_defaults(fn=cmd_pm_mirror)
    sub.add_parser("pm-pull").set_defaults(fn=cmd_pm_pull)

    sub.add_parser("dod").set_defaults(fn=cmd_dod)

    # P4: parallel board + autonomous multi-item loop commands.
    sp = sub.add_parser("item-activate"); sp.add_argument("--id", required=True)
    sp.set_defaults(fn=cmd_item_activate)
    sp = sub.add_parser("active-set"); sp.add_argument("--id", default=None)
    sp.add_argument("--clear", action="store_true"); sp.set_defaults(fn=cmd_active_set)
    sp = sub.add_parser("board-next"); sp.add_argument("--json", dest="as_json", action="store_true")
    sp.set_defaults(fn=cmd_board_next)
    sub.add_parser("board-dod").set_defaults(fn=cmd_board_dod)

    sp = sub.add_parser("persona")
    sp.add_argument("--observe", default=None)
    sp.add_argument("--kind", default="preference")
    sp.add_argument("--promote", default=None)
    sp.add_argument("--category", default="preference")
    sp.add_argument("--forget", default=None)
    sp.add_argument("--json", dest="as_json", action="store_true")
    sp.set_defaults(fn=cmd_persona)

    sp = sub.add_parser("next"); sp.add_argument("--json", dest="as_json", action="store_true")
    sp.set_defaults(fn=cmd_next)

    sub.add_parser("vault-sync").set_defaults(fn=cmd_vault_sync)
    sp = sub.add_parser("vault-push"); sp.add_argument("--remote", default=None)
    sp.set_defaults(fn=cmd_vault_push)

    sp = sub.add_parser("runner"); sp.add_argument("--mode", choices=("github", "self-hosted"),
                                                   default="github")
    sp.add_argument("--repo-url", dest="repo_url", default=None); sp.set_defaults(fn=cmd_runner)

    sp = sub.add_parser("route"); sp.add_argument("text")
    sp.add_argument("--json", dest="as_json", action="store_true"); sp.set_defaults(fn=cmd_route)

    sp = sub.add_parser("remember"); sp.add_argument("text"); sp.add_argument("--tags", default="")
    sp.set_defaults(fn=cmd_remember)

    sp = sub.add_parser("recall"); sp.add_argument("query"); sp.add_argument("--k", default="5")
    sp.add_argument("--json", dest="as_json", action="store_true"); sp.set_defaults(fn=cmd_recall)

    sp = sub.add_parser("codex"); sp.add_argument("--probe", action="store_true")
    sp.add_argument("--json", dest="as_json", action="store_true"); sp.set_defaults(fn=cmd_codex)

    sp = sub.add_parser("opencode"); sp.add_argument("--probe", action="store_true")
    sp.add_argument("--json", dest="as_json", action="store_true"); sp.set_defaults(fn=cmd_opencode)

    sp = sub.add_parser("kimi"); sp.add_argument("--probe", action="store_true")
    sp.add_argument("--json", dest="as_json", action="store_true"); sp.set_defaults(fn=cmd_kimi)

    sp = sub.add_parser("glm"); sp.add_argument("--probe", action="store_true")
    sp.add_argument("--json", dest="as_json", action="store_true"); sp.set_defaults(fn=cmd_glm)

    sp = sub.add_parser("scan-markers"); sp.add_argument("path", nargs="?", default=None)
    sp.set_defaults(fn=cmd_scan_markers)
    sp = sub.add_parser("agents"); sp.add_argument("--json", dest="as_json", action="store_true")
    sp.set_defaults(fn=cmd_agents)

    sub.add_parser("trace-verify").set_defaults(fn=cmd_trace_verify)
    sub.add_parser("version").set_defaults(fn=cmd_version)
    sp = sub.add_parser("package"); sp.add_argument("--out", required=True); sp.set_defaults(fn=cmd_package)
    sp = sub.add_parser("update"); sp.add_argument("--source", required=True); sp.set_defaults(fn=cmd_update)
    sub.add_parser("gen").set_defaults(fn=cmd_gen)
    sub.add_parser("gen-status").set_defaults(fn=cmd_gen_status)
    sp = sub.add_parser("install"); sp.add_argument("--yes", action="store_true")
    sp.add_argument("--force", action="store_true"); sp.add_argument("--prefix", default="z")
    sp.add_argument("--tag", default=None); sp.set_defaults(fn=cmd_install)
    sp = sub.add_parser("uninstall"); sp.add_argument("--prefix", default="z")
    sp.add_argument("--tag", default=None); sp.set_defaults(fn=cmd_uninstall)

    for name, fn in (("status", cmd_status), ("repair", cmd_repair), ("doctor", cmd_doctor)):
        sub.add_parser(name).set_defaults(fn=fn)

    args = p.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
