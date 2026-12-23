#!/usr/bin/env python3
"""Zaude - PreToolUse (Bash|PowerShell): deny wildcard deletes in the shared scratchpad.

Why: every agent of a session shares one scratchpad directory. A pattern
cleanup (`rm scratchpad/*.patch`, `rm -rf scratchpad/*`,
`find scratchpad -name ... -delete`) wipes other agents' tools, prompts and
review verdicts mid-run. Deleting exact filenames, or anything inside the
agent's own subfolder, stays allowed.

Config (~/.zaude/config.json): "scratchpad_marker": "scratchpad" (the path
segment that names the shared folder; default "scratchpad"; "" = off).
"""
import json
import os
import re
import sys

_DEL = r"(?:\brm\b|\bdel\b|\berase\b|remove-item|\bri\b|-delete\b|\bshred\b|\bunlink\b)"


def marker() -> str:
    try:
        with open(os.path.expanduser("~/.zaude/config.json"), encoding="utf-8") as f:
            m = json.load(f).get("scratchpad_marker", "scratchpad")
        return str(m) if m is not None else ""
    except (OSError, ValueError, AttributeError):
        return "scratchpad"


def main() -> int:
    try:
        data = json.load(sys.stdin)
    except Exception:
        return 0
    mk = marker()
    if not mk:
        return 0
    m = re.escape(mk)
    cmd = (data.get("tool_input") or {}).get("command") or ""
    head = re.split(r"<<-?\s*['\"]?\w+['\"]?", cmd, maxsplit=1)[0]
    if mk.lower() not in head.lower() or not re.search(_DEL, head, re.I):
        return 0
    bad = False
    for seg in re.split(r"&&|\|\||;|\n|\|", head):
        if mk.lower() not in seg.lower() or not re.search(_DEL, seg, re.I):
            continue
        # A wildcard right under the shared folder (not inside an own subfolder),
        # a recursive rm of the folder itself, or a find over its root that deletes by pattern.
        if re.search(m + r"[/\\]+[^/\\\s'\"]*[*?\[]", seg, re.I):
            bad = True
        if re.search(r"\bfind\b[^|;&]*" + m + r"[/\\'\"]*(?:\s|$)[^|;&]*(?:-name|-iname|-regex)[^|;&]*"
                     r"(?:-delete|-exec\s+rm)", seg, re.I):
            bad = True
        if re.search(r"rm\s+-[a-z]*r[a-z]*\s+['\"]?[^\s'\"]*" + m + r"[/\\]*['\"]?(?:\s|$)", seg, re.I):
            bad = True
    if not bad:
        return 0
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": (
            "Blocked: wildcard/recursive delete in the SHARED session scratchpad. Other agents' tools, prompts "
            "and review verdicts live there. Delete only exact filenames you created, or keep your files in "
            "<scratchpad>/<your-name>/ and delete inside that subfolder."),
    }}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
