#!/usr/bin/env python3
"""Zaude - PreToolUse (Bash|PowerShell): reads of noisy result commands must be filtered.

Why: a single test-result or log read can print tens of kilobytes straight into
an agent's context. Agents re-read results several times, so they reach their
hand-over size after a few dozen calls, and most of the spend becomes the agent
re-reading its own context. Filtering at the source is the cheapest fix.

Rule: a command matching one of the configured patterns must either pipe into
grep/head/tail/cut/awk/sed/wc (or Select-String/Select-Object) or redirect to a
file (`> f`), then read slices of that file.

Config (~/.zaude/config.json):
  "noisy_commands": ["run_suite\\.py[^|\\n]*--results", "docker logs\\b"]
[] or missing = off.
"""
import json
import os
import re
import sys

_FILTER = re.compile(
    r"\|\s*(grep|rg|head|tail|cut|awk|sed|wc|Select-String|Select-Object)\b"
    r"|(^|[^0-9&>])>{1,2}\s*[\"']?[\w$/.:\\~-]"
)


def load_patterns() -> list:
    try:
        with open(os.path.expanduser("~/.zaude/config.json"), encoding="utf-8") as f:
            pats = json.load(f).get("noisy_commands") or []
    except (OSError, ValueError, AttributeError):
        return []
    out = []
    for p in pats:
        try:
            out.append(re.compile(str(p)))
        except re.error:
            continue
    return out


def main() -> int:
    try:
        data = json.load(sys.stdin)
    except Exception:
        return 0
    pats = load_patterns()
    if not pats:
        return 0
    cmd = (data.get("tool_input") or {}).get("command") or ""
    head = re.split(r"<<-?\s*['\"]?\w+['\"]?", cmd, maxsplit=1)[0]
    for seg in re.split(r"\n|;|&&", head):
        if any(p.search(seg) for p in pats) and not _FILTER.search(seg):
            print(json.dumps({"hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": (
                    "Blocked: an unfiltered read of a noisy result command. Its full output would land in your "
                    "context and be re-read on every later call. Pipe it, e.g. "
                    "`... | grep -E 'RESULT|VERDICT|FAIL|rc=[1-9]' | head -40`, or redirect `> <scratch file>` "
                    "and read slices with grep/head."),
            }}))
            return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
