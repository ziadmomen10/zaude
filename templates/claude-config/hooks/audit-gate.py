#!/usr/bin/env python3
"""Zaude - PreToolUse (Bash|PowerShell) independent-audit push gate.

Why: "no narrow fixes" written in a rules file is not enforced; the session
that wrote a fix is the worst judge of whether it is narrow. This hook refuses
a push to a protected branch unless an INDEPENDENT auditor (given only the rule
and the diff, never the builder's reasoning) has signed off on the EXACT sha.

An audit file passes when it contains both lines:
    AUDITED HEAD: <full 40-char sha being pushed>
    VERDICT: 0 NARROW
The main session never writes or edits that verdict itself.

Config (~/.zaude/config.json):
  "audit_gate": {
    "branches": ["release-line"],             # pushes whose refspec targets one of these are gated; [] = off
    "audit_glob": "~/audits/AUDIT_*.md",       # where audit files live (glob, ~ expanded)
    "verdict_pattern": "VERDICT:\\s*0 NARROW\\b"
  }
The git dir is taken from `git -C <dir>` in the command, else the hook's cwd.
Fails open on missing config; fails CLOSED when a gated push's sha cannot be resolved.
"""
import glob
import json
import os
import re
import shlex
import subprocess
import sys


def load_cfg() -> dict:
    try:
        with open(os.path.expanduser("~/.zaude/config.json"), encoding="utf-8") as f:
            cfg = json.load(f).get("audit_gate") or {}
        return cfg if isinstance(cfg, dict) else {}
    except (OSError, ValueError, AttributeError):
        return {}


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
    branches = [str(b) for b in (cfg.get("branches") or []) if b]
    audit_glob = os.path.expanduser(str(cfg.get("audit_glob") or ""))
    verdict_re = str(cfg.get("verdict_pattern") or r"VERDICT:\s*0 NARROW\b")
    if not branches or not audit_glob:
        return 0
    cmd = (data.get("tool_input") or {}).get("command") or ""
    if "push" not in cmd or not any(b in cmd for b in branches):
        return 0
    for seg in re.split(r"&&|\|\||;|\n", cmd):
        if not re.search(r"\bgit\b", seg) or not re.search(r"\bpush\b", seg):
            continue
        if not any(b in seg for b in branches):
            continue
        # posix=False keeps Windows backslash paths intact; strip the quotes ourselves.
        try:
            toks = [t.strip("\"'") for t in shlex.split(seg, posix=False)]
        except ValueError:
            toks = seg.split()
        gdir = str(data.get("cwd") or os.getcwd())
        if "-C" in toks:
            i = toks.index("-C")
            if i + 1 < len(toks):
                gdir = toks[i + 1]
        src = "HEAD"
        for t in toks:
            if ":" in t and any(t.endswith(b) or t.endswith("refs/heads/" + b) for b in branches):
                src = t.split(":", 1)[0] or "HEAD"
        try:
            sha = subprocess.run(["git", "-C", gdir, "rev-parse", src + "^{commit}"],
                                 capture_output=True, text=True, timeout=20).stdout.strip()
        except Exception:
            sha = ""
        if not re.fullmatch(r"[0-9a-f]{40}", sha or ""):
            deny("AUDIT GATE: could not resolve the sha being pushed to a protected branch "
                 f"(dir={gdir}, src={src}). Push with an explicit refspec `<sha>:refs/heads/<branch>`.")
            return 0
        ok = False
        for f in glob.glob(audit_glob):
            try:
                with open(f, encoding="utf-8", errors="replace") as fh:
                    txt = fh.read()
            except OSError:
                continue
            if re.search(r"AUDITED HEAD:\s*" + sha + r"\b", txt) and re.search(verdict_re, txt):
                ok = True
                break
        if not ok:
            deny(f"AUDIT GATE: no clean independent audit for {sha[:12]}. Required: a file matching "
                 f"{audit_glob} with 'AUDITED HEAD: {sha}' and 'VERDICT: 0 NARROW', written by an auditor "
                 "given only the rule + the diff. Remove every NARROW item, re-audit the new head, then push. "
                 "Never write or edit the verdict yourself.")
            return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
