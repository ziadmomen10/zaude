#!/usr/bin/env python3
"""Zaude - PreToolUse (Agent|Task) brief guard.

Why: a rule that lives only in CLAUDE.md, memory and reminders drifts. The
main session forgets it under load and sub-agents never see it unless the
brief carries it. This hook refuses an Agent launch whose brief lacks the
agreed way of working, so the rule travels with every brief.

The agreed way it checks for (see docs/19-field-workflow.md, "AI leads"):
  - a fix only REMOVES a rule or gives the AI a SERVER FACT;
  - no narrow / case-by-case fixes; a fix covers its whole class;
  - a builder (a brief that pushes) ends its report with a CLASS line:
      CLASS: <name>; members: <list>; rule removed: <what>; server facts given: <what>

Config (~/.zaude/config.json), all optional:
  "agent_brief_guard": {
    "enabled": true,
    "scope_patterns": ["my-product"],     # brief must mention one (case-insensitive) to be checked; [] = every brief
    "required_terms": ["REMOVE", "SERVER FACT", "narrow"],
    "builder_pattern": "\\bpush\\b",       # a brief matching this is a builder brief
    "readonly_pattern": "read only|read-only|do not (edit|push)",
    "builder_marker": "CLASS:",
    "exempt_types": ["explore", "claude-code-guide", "web-fetch", "statusline-setup"]
  }

Missing/invalid config or "enabled": false -> allow everything (fail-open).
"""
import json
import os
import re
import sys

DEFAULTS = {
    "enabled": False,
    "scope_patterns": [],
    "required_terms": ["REMOVE", "SERVER FACT", "narrow"],
    "builder_pattern": r"\bpush\b",
    "readonly_pattern": r"read only|read-only|do not (edit|push)",
    "builder_marker": "CLASS:",
    "exempt_types": ["explore", "claude-code-guide", "web-fetch", "statusline-setup"],
}


def load_cfg() -> dict:
    try:
        with open(os.path.expanduser("~/.zaude/config.json"), encoding="utf-8") as f:
            raw = json.load(f).get("agent_brief_guard") or {}
    except (OSError, ValueError, AttributeError):
        return dict(DEFAULTS)
    cfg = dict(DEFAULTS)
    if isinstance(raw, dict):
        cfg.update({k: v for k, v in raw.items() if k in DEFAULTS})
    return cfg


def deny(reason: str) -> None:
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": reason,
    }}))


def main() -> int:
    try:
        data = json.load(sys.stdin)
    except Exception:
        return 0
    cfg = load_cfg()
    if not cfg.get("enabled"):
        return 0
    ti = data.get("tool_input") or {}
    if (ti.get("subagent_type") or "").lower() in {str(t).lower() for t in cfg["exempt_types"]}:
        return 0
    prompt = ti.get("prompt") or ""
    scope = [str(s) for s in cfg["scope_patterns"] if s]
    if scope and not any(s.lower() in prompt.lower() for s in scope):
        return 0
    try:
        missing = [t for t in cfg["required_terms"] if not re.search(re.escape(str(t)), prompt, re.I)]
        is_builder = re.search(cfg["builder_pattern"], prompt, re.I) and not re.search(
            cfg["readonly_pattern"], prompt, re.I)
    except re.error:
        return 0
    if missing:
        deny("AGREED-WAY GATE: this brief lacks the AI-leads block (missing: "
             + ", ".join(repr(m) for m in missing) + "). Add it: a fix only REMOVES a rule or gives the AI a "
             "SERVER FACT; never add a hold, refusal, regex classifier, canned message, template, cap or "
             "'safe default'; NO narrow or case-by-case fixes (cover the whole class); if a fix seems to need "
             "a new rule, STOP and report to the main session instead of building it.")
        return 0
    if is_builder and cfg["builder_marker"] not in prompt:
        deny("AGREED-WAY GATE: a builder brief (it pushes) must require the final report line "
             "\"CLASS: <name>; members: <list>; rule removed: <what>; server facts given: <what>\" "
             "(the class plus at least two other members it covers). Add it and relaunch.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
