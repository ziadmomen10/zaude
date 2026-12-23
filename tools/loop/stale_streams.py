#!/usr/bin/env python3
"""Stale-stream check: no stream of work may sit silently.

Plain script, no model call. Reads the stream register and prints every
in-scope stream nobody has moved for longer than the limit, plus a warning
when the register itself was not updated recently.

Register: tab-separated, header row (extra columns are allowed):
  id  stream  scope  state  last_moved_utc  next_step  waiting_on
scope:          in | parked          (parked = the operator said so)
state:          building | proving | auditing | ready | waiting-operator | done | parked
last_moved_utc: ISO time of the last REAL movement (a commit, a result or verdict file,
                a deploy), e.g. 2026-01-31T13:30Z. Never bump it without real movement.

Register path: --register, else $ZAUDE_STREAMS_REGISTER, else ./STREAMS_REGISTER.tsv
Usage: python stale_streams.py [--hours 8] [--register-max-age 4] [--register PATH]
Exit 0 = nothing stale; exit 1 = a stale stream, or a stale/missing/bad register.
"""
import argparse
import datetime as dt
import os
import sys

QUIET_STATES = {"done", "closed", "parked", "waiting-operator"}
NEED = ["id", "stream", "scope", "state", "last_moved_utc", "next_step", "waiting_on"]


def parse_time(text):
    text = text.strip().replace("Z", "")
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=float, default=8.0, help="stale after this many hours without movement")
    ap.add_argument("--register-max-age", type=float, default=4.0, help="hours before the register itself is stale")
    ap.add_argument("--register", default=os.environ.get("ZAUDE_STREAMS_REGISTER", "STREAMS_REGISTER.tsv"))
    args = ap.parse_args()
    now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    bad = 0

    if not os.path.isfile(args.register):
        print("STALE_STREAMS REGISTER MISSING: %s" % args.register)
        return 1
    reg_mtime = dt.datetime.fromtimestamp(os.path.getmtime(args.register), dt.timezone.utc).replace(tzinfo=None)
    reg_age_h = (now - reg_mtime).total_seconds() / 3600.0
    if reg_age_h > args.register_max_age:
        print("STALE_STREAMS REGISTER NOT UPDATED for %.1f h (limit %.0f h): update it from real evidence first"
              % (reg_age_h, args.register_max_age))
        bad += 1

    with open(args.register, encoding="utf-8") as f:
        lines = [ln.rstrip("\n") for ln in f if ln.strip() and not ln.startswith("#")]
    if not lines:
        print("STALE_STREAMS REGISTER EMPTY")
        return 1
    header = [h.strip() for h in lines[0].split("\t")]
    missing = [h for h in NEED if h not in header]
    if missing:
        print("STALE_STREAMS REGISTER BAD HEADER, missing: %s" % ", ".join(missing))
        return 1
    idx = {h: header.index(h) for h in NEED}
    total = active = 0
    stale = []
    for ln in lines[1:]:
        cells = ln.split("\t")
        cells += [""] * max(0, len(header) - len(cells))
        row = {h: cells[idx[h]].strip() for h in NEED}
        total += 1
        if row["scope"].lower() != "in" or row["state"].lower() in QUIET_STATES:
            continue
        active += 1
        moved = parse_time(row["last_moved_utc"])
        if moved is None:
            stale.append((float("inf"), row, "no readable last_moved_utc"))
            continue
        age_h = (now - moved).total_seconds() / 3600.0
        if age_h > args.hours:
            stale.append((age_h, row, ""))
    stale.sort(key=lambda t: -t[0])
    for age_h, row, why in stale:
        age = "age unknown" if age_h == float("inf") else "%.1f h" % age_h
        print("STALE %s | %s | state=%s | not moved for %s%s | next: %s | waiting on: %s" % (
            row["id"], row["stream"], row["state"], age, (" (" + why + ")") if why else "",
            row["next_step"], row["waiting_on"]))
    bad += len(stale)
    print("STALE_STREAMS total=%d active=%d stale=%d limit_h=%.0f register_age_h=%.1f"
          % (total, active, len(stale), args.hours, reg_age_h))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
