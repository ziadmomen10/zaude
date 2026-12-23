#!/usr/bin/env python3
"""Zaude - PreToolUse (Bash|PowerShell): deny compound `cd <dir> && ...` commands.

Why: Claude Code can ask for approval on a compound cd command even in a
bypass-permissions session. In an unattended run that prompt stalls the agent
until a human taps it. Denying here returns a reason the agent acts on at
once: it retries with absolute paths, so nothing waits on a human.

Config (~/.zaude/config.json): "no_compound_cd": false turns it off (default on).
"""
import json
import os
import re
import sys

# cd / pushd / Set-Location / sl joined to another command by && || ; | or a
# newline, in either order, or inside a ( ... ) subshell.
_CD = r"(?:cd|pushd|popd|set-location|sl|push-location)"
_JOIN = r"(?:&&|\|\||;|\||\n)"
_PATTERNS = [
    re.compile(r"(?:^|" + _JOIN + r"|\()\s*" + _CD + r"(?:\s|$)[^\n]*?" + _JOIN, re.I),
    re.compile(_JOIN + r"\s*" + _CD + r"(?:\s|$)", re.I),
    re.compile(r"\(\s*" + _CD + r"\s", re.I),
]


def enabled() -> bool:
    try:
        with open(os.path.expanduser("~/.zaude/config.json"), encoding="utf-8") as f:
            return json.load(f).get("no_compound_cd", True) is not False
    except (OSError, ValueError, AttributeError):
        return True


def main() -> int:
    try:
        data = json.load(sys.stdin)
    except Exception:
        return 0
    if not enabled():
        return 0
    cmd = (data.get("tool_input") or {}).get("command") or ""
    # Ignore a cd inside a heredoc body: look only before the first heredoc marker.
    head = re.split(r"<<-?\s*['\"]?\w+['\"]?", cmd, maxsplit=1)[0]
    # Single-quoted text is literal data (sed/grep patterns, messages), never a cd the shell runs.
    head = re.sub(r"'[^']*'", "''", head)
    if not any(p.search(head) for p in _PATTERNS):
        return 0
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": (
            "Blocked: a compound `cd <dir> && ...` / `cd <dir>; ...` / `(cd ...)` / pushd command can trigger "
            "an approval prompt even in bypass mode and stall an unattended run. Retry the SAME command "
            "without cd: absolute paths, `git -C <dir>`, `env -C <dir> <cmd>`, `npm --prefix <dir>`, or "
            "`python <abs-path-to-script>`. (In PowerShell: absolute paths, no Set-Location.)"),
    }}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
