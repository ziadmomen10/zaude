#!/usr/bin/env python3
"""Atomic stream-register row upsert (companion of stale_streams.py).

Usage:
  python reg_update.py <id> <state> <next_step> [<stream> [<scope>]]
Updates state, last_moved_utc (now) and next_step of row <id>, or appends a new
row (a new row needs <stream>; scope defaults to "in").

Safety: an agent once truncated a shared register to one byte and the main
session committed it. This tool therefore never writes a register that would
come out SHORTER than it went in, and it replaces the file atomically
(temp file in the same folder + os.replace), so a crash never leaves half a file.

Register path: $ZAUDE_STREAMS_REGISTER, else ./STREAMS_REGISTER.tsv
"""
import datetime
import os
import sys
import tempfile

HEADER = "\t".join(["id", "stream", "scope", "state", "last_moved_utc", "next_step", "waiting_on"])


def main() -> int:
    if len(sys.argv) < 4:
        print(__doc__)
        return 2
    path = os.environ.get("ZAUDE_STREAMS_REGISTER", "STREAMS_REGISTER.tsv")
    rid, state, nxt = sys.argv[1:4]
    stream = sys.argv[4] if len(sys.argv) > 4 else None
    scope = sys.argv[5] if len(sys.argv) > 5 else "in"
    if any("\t" in v or "\n" in v for v in (rid, state, nxt, stream or "", scope)):
        print("REG refused: values may not contain tabs or newlines")
        return 2
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            text = f.read()
    else:
        text = HEADER + "\n"
    lines = text.split("\n")
    before = len([ln for ln in lines if ln.strip()])
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    hit = False
    for i, ln in enumerate(lines):
        c = ln.split("\t")
        if c and c[0] == rid and len(c) >= 6:
            c[3], c[4], c[5] = state, now, nxt
            if stream:
                c[1] = stream
            lines[i] = "\t".join(c)
            hit = True
    if not hit:
        if not stream:
            print("REG refused: a new row needs <stream>")
            return 2
        row = "\t".join([rid, stream, scope, state, now, nxt, "-"])
        if lines and lines[-1] == "":
            lines.insert(len(lines) - 1, row)
        else:
            lines.append(row)
    out = "\n".join(lines)
    after = len([ln for ln in out.split("\n") if ln.strip()])
    if after < before:
        print("REG refused: the register would shrink (%d -> %d rows)" % (before, after))
        return 1
    folder = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".reg_")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(out)
        os.replace(tmp, path)
    except Exception:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise
    print("REG", "updated" if hit else "added", rid, "rows=%d" % after)
    return 0


if __name__ == "__main__":
    sys.exit(main())
