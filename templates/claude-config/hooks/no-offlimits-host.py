#!/usr/bin/env python3
"""Zaude - PreToolUse (Bash|PowerShell): deny any network command aimed at an off-limits host.

Why: "never touch host X" written in a rules file is a memory, not a guard. A
connection tool (ssh/scp/sftp/rsync/curl/wget/nc/telnet/ping/nmap/...) used in
the same command as an off-limits address or hostname is denied outright.
Plain text searches that only mention the address (grep/rg) stay allowed.

Config (~/.zaude/config.json):
  "offlimits_hosts": ["192.0.2.10", "prod-db.example.com"],
  "offlimits_exempt_cwds": ["/path/to/the/one/project/that/owns/that/host"]
[] or missing = off. A session whose cwd is (inside) an exempt path is not checked.
"""
import json
import os
import re
import sys

_NET = re.compile(
    r"\b(ssh|scp|sftp|rsync|curl|wget|nc|ncat|netcat|telnet|ping|nmap|mosh|"
    r"Invoke-WebRequest|Invoke-RestMethod|Test-NetConnection|iwr|irm)\b",
    re.I,
)


def load_cfg():
    try:
        with open(os.path.expanduser("~/.zaude/config.json"), encoding="utf-8") as f:
            cfg = json.load(f)
        hosts = [str(h) for h in (cfg.get("offlimits_hosts") or []) if h]
        exempt = [str(p) for p in (cfg.get("offlimits_exempt_cwds") or []) if p]
        return hosts, exempt
    except (OSError, ValueError, AttributeError):
        return [], []


def _norm(p: str) -> str:
    return p.replace("\\", "/").rstrip("/").lower()


def main() -> int:
    try:
        data = json.load(sys.stdin)
    except Exception:
        return 0
    hosts, exempt = load_cfg()
    if not hosts:
        return 0
    cwd = _norm(str(data.get("cwd") or ""))
    for e in exempt:
        e = _norm(os.path.expanduser(e))
        if cwd == e or cwd.startswith(e + "/"):
            return 0
    cmd = (data.get("tool_input") or {}).get("command") or ""
    if not _NET.search(cmd):
        return 0
    hit = next((h for h in hosts
                if re.search(r"(?<![0-9A-Za-z.-])" + re.escape(h) + r"(?![0-9A-Za-z-])", cmd)), None)
    if not hit:
        return 0
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": (
            f"Blocked: {hit} is OFF LIMITS (offlimits_hosts in ~/.zaude/config.json). Never connect to it. "
            "Use the target host your project rules name."),
    }}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
