#!/usr/bin/env python3
"""Host hygiene: every tick, list each shared test host's load and every job container on it,
and flag the ones that waste capacity.

Why: shared test hosts silently fill up with jobs for superseded heads, dead
launchers and parked streams; every live run then crawls at a fraction of its
speed. Read-only: it never cancels anything. The main session cancels a flagged
job (announced, by exact id) after checking its owner.

Flags:
  OVERLOAD       1-min load > factor x nproc: launch nothing new on this host.
  PARKED_STREAM  the container name contains the id of a register row whose state is
                 parked/done/closed (see stale_streams.py for the register format).
  OLD            a job container older than --max-age-h hours.
Service containers (names matching --service-re) are never flagged as jobs.

Hosts: --hosts a,b or $ZAUDE_TEST_HOSTS (comma-separated ssh targets, e.g. ci@192.0.2.10).
Usage: python host_hygiene.py --hosts ci@192.0.2.10,ci@192.0.2.11 [--register STREAMS_REGISTER.tsv]
Exit 0 = clean; 1 = at least one flag; 2 = a host could not be read.
"""
import argparse
import calendar
import os
import re
import subprocess
import sys
import time

REMOTE = ("echo NPROC=$(nproc); echo LOAD=$(cut -d' ' -f1 /proc/loadavg); "
          "docker ps --format '{{.Names}}|{{.CreatedAt}}' 2>/dev/null")
QUIET = {"parked", "done", "closed", "cancelled"}


def parked_ids(register):
    if not register or not os.path.isfile(register):
        return set()
    with open(register, encoding="utf-8") as f:
        rows = [ln.rstrip("\n").split("\t") for ln in f if ln.strip() and not ln.startswith("#")]
    if not rows or "id" not in rows[0] or "state" not in rows[0]:
        return set()
    i, s = rows[0].index("id"), rows[0].index("state")
    return {r[i].strip() for r in rows[1:] if len(r) > max(i, s) and r[s].strip().lower() in QUIET and r[i].strip()}


def age_s(created):
    m = re.match(r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})", created or "")
    if not m:
        return None
    return time.time() - calendar.timegm(time.strptime(m.group(1), "%Y-%m-%d %H:%M:%S"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hosts", default=os.environ.get("ZAUDE_TEST_HOSTS", ""))
    ap.add_argument("--register", default=os.environ.get("ZAUDE_STREAMS_REGISTER", ""))
    ap.add_argument("--factor", type=float, default=1.3)
    ap.add_argument("--max-age-h", type=float, default=6.0)
    ap.add_argument("--service-re", default=r"^(runner|actions-runner|registry|proxy)")
    args = ap.parse_args()
    hosts = [h.strip() for h in args.hosts.split(",") if h.strip()]
    if not hosts:
        print("HOST_HYGIENE no hosts (use --hosts or ZAUDE_TEST_HOSTS)")
        return 2
    parked = parked_ids(args.register)
    service = re.compile(args.service_re)
    flags = unreadable = 0
    for h in hosts:
        try:
            r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", h, REMOTE],
                               capture_output=True, text=True, timeout=40)
            out = r.stdout
        except Exception:
            out = ""
        m_n, m_l = re.search(r"NPROC=(\d+)", out), re.search(r"LOAD=([\d.]+)", out)
        if not (m_n and m_l):
            print("HOST %s UNREADABLE" % h)
            unreadable += 1
            continue
        nproc, load = int(m_n.group(1)), float(m_l.group(1))
        over = load > args.factor * nproc
        jobs = [ln.split("|", 1) for ln in out.splitlines() if "|" in ln and "=" not in ln.split("|", 1)[0]]
        jobs = [(n.strip(), c) for n, c in jobs if not service.search(n.strip())]
        print("HOST %s load=%.1f nproc=%d jobs=%d%s" % (h, load, nproc, len(jobs), " OVERLOAD" if over else ""))
        flags += 1 if over else 0
        for name, created in jobs:
            why = []
            a = age_s(created)
            if a is not None and a > args.max_age_h * 3600:
                why.append("OLD %.1fh" % (a / 3600))
            pid = next((p for p in parked if p in name), None)
            if pid:
                why.append("PARKED_STREAM %s" % pid)
            if why:
                flags += 1
                print("  FLAG %s %s" % (name, " ".join(why)))
    print("HOST_HYGIENE hosts=%d flags=%d unreadable=%d" % (len(hosts), flags, unreadable))
    return 2 if unreadable else (1 if flags else 0)


if __name__ == "__main__":
    sys.exit(main())
