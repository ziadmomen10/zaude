#!/usr/bin/env python3
"""Zaude - PreToolUse (Bash|PowerShell): an expensive run needs the main session's OK token.

Why: a sub-agent launching a multi-hour full test suite on an intermediate head
blocks shared test hosts for everyone, and the run cannot serve as the release
proof. One full suite per RELEASE head; the main session decides which head that
is. This hook makes that decision mechanical: the command must carry
`<TOKEN_ENV>=<head sha, 7-40 hex>`, which the main session hands out after it
checked the head can serve as the release run.

Config (~/.zaude/config.json):
  "expensive_runs": [
    {"pattern": "run_suite\\.py\\s+full\\b.*--launch", "token_env": "MAIN_OK_FULL",
     "hint": "use a targeted run for an intermediate head"}
  ]
Each pattern is a regex matched against the command (before any heredoc body).
[] or missing config = off. Dry runs and reads never match if your pattern
requires the launch flag.
"""
import json
import os
import re
import sys


def load_rules() -> list:
    try:
        with open(os.path.expanduser("~/.zaude/config.json"), encoding="utf-8") as f:
            rules = json.load(f).get("expensive_runs") or []
        return [r for r in rules if isinstance(r, dict) and r.get("pattern")]
    except (OSError, ValueError, AttributeError):
        return []


def main() -> int:
    try:
        data = json.load(sys.stdin)
    except Exception:
        return 0
    rules = load_rules()
    if not rules:
        return 0
    cmd = (data.get("tool_input") or {}).get("command") or ""
    head = re.split(r"<<-?\s*['\"]?\w+['\"]?", cmd, maxsplit=1)[0]
    for rule in rules:
        token = str(rule.get("token_env") or "MAIN_OK_FULL")
        try:
            if not re.search(str(rule["pattern"]), head):
                continue
        except re.error:
            continue
        if re.search(re.escape(token) + r"=[0-9a-f]{7,40}\b", head):
            continue
        reason = ("Blocked: this command launches an expensive full run. One full run per RELEASE head, and "
                  "only with the main session's OK. " + str(rule.get("hint") or "") +
                  f" If this head IS the release candidate, ask the main session for the OK and re-run with "
                  f"{token}=<head sha> in the command.")
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason.strip(),
        }}))
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
