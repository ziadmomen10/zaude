#!/usr/bin/env python3
"""cheap_watch.py: the no-LLM watchdog.

Why: a model-driven watch cron wakes a large main session many times a day only
to find nothing changed; nearly all of that spend is the session re-reading its
own context. This is a plain script instead. It runs a few cheap fact probes,
compares each with the last snapshot and prints WAKE lines only when a fact
changed. Wake the main session only when it prints at least one WAKE line.

Config (JSON): --config, else $ZAUDE_WATCH_CONFIG, else ./watch.json
  {
    "state": ".cheap_watch_state.json",          # optional, relative to the config file
    "probes": [
      {"name": "ci-reds",  "cmd": "gh run list --status failure --limit 5 --json databaseId --jq '.[].databaseId'"},
      {"name": "pr-heads", "cmd": "gh pr list --json number,headRefOid --jq '.[]|\"\\(.number) \\(.headRefOid)\"'"},
      {"name": "app-up",   "cmd": "curl -s -o /dev/null -w '%{http_code}' https://app.example.com/health",
       "confirm_runs": 2, "timeout": 20}
    ]
  }
Each probe is a shell command; its stripped stdout is the fact. "confirm_runs": N
(default 1) reports a change only after the new value was seen N runs in a row,
so one network blip never wakes anyone. A probe that times out or exits non-zero
records "ERROR rc=<n>" as its fact (so a probe that starts failing is a change too).
Probes are READ-ONLY by contract: never put a command that launches, cancels or
writes anything in this file.

Usage:  python cheap_watch.py            -> WAKE lines; exit 1 = something changed, 0 = quiet
        python cheap_watch.py --loop 300 -> re-check every 300 s (from a plain shell, never inside an agent)
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import time


def load_config(path):
    with open(path, encoding="utf-8") as f:
        cfg = json.load(f)
    probes = [p for p in (cfg.get("probes") or []) if isinstance(p, dict) and p.get("name") and p.get("cmd")]
    state = cfg.get("state") or ".cheap_watch_state.json"
    if not os.path.isabs(state):
        state = os.path.join(os.path.dirname(os.path.abspath(path)), state)
    return probes, state


def run_probe(p):
    try:
        r = subprocess.run(p["cmd"], shell=True, capture_output=True, text=True,
                           timeout=float(p.get("timeout", 60)))
    except subprocess.TimeoutExpired:
        return "ERROR timeout"
    if r.returncode != 0:
        return "ERROR rc=%d" % r.returncode
    return (r.stdout or "").strip()


def short(v, n=160):
    v = v.replace("\n", " | ")
    return v if len(v) <= n else v[:n] + "... (sha " + hashlib.sha256(v.encode()).hexdigest()[:10] + ")"


def once(cfg_path):
    probes, state_path = load_config(cfg_path)
    try:
        with open(state_path, encoding="utf-8") as f:
            state = json.load(f)
    except (OSError, ValueError):
        state = {}
    wakes = []
    for p in probes:
        name = p["name"]
        need = max(1, int(p.get("confirm_runs", 1)))
        cur = run_probe(p)
        st = state.get(name) or {}
        if "value" not in st:  # first run: baseline silently
            state[name] = {"value": cur, "pending": None, "seen": 0}
            continue
        if cur == st["value"]:
            st["pending"], st["seen"] = None, 0
        elif cur == st.get("pending"):
            st["seen"] = int(st.get("seen", 0)) + 1
        else:
            st["pending"], st["seen"] = cur, 1
        if st.get("pending") is not None and st["seen"] >= need:
            wakes.append("WAKE %s: %s -> %s" % (name, short(st["value"]), short(cur)))
            st["value"], st["pending"], st["seen"] = cur, None, 0
        state[name] = st
    tmp = state_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=1)
    os.replace(tmp, state_path)
    for w in wakes:
        print(w)
    return 1 if wakes else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=os.environ.get("ZAUDE_WATCH_CONFIG", "watch.json"))
    ap.add_argument("--loop", type=int, default=0, help="seconds between checks (0 = run once)")
    args = ap.parse_args()
    if not args.loop:
        return once(args.config)
    while True:
        once(args.config)
        sys.stdout.flush()
        time.sleep(max(30, args.loop))


if __name__ == "__main__":
    sys.exit(main())
