# Evidence ledger (tier-4 = done with evidence)

One row per shipped change. Without a PASS row a change is "built", never "fixed" or "done".

| change | deployed sha | proven in the running service (marker / start time after deploy) | end-user journey (before -> after) | positive control: the NEW path ran | rollback tested | verdict |
|---|---|---|---|---|---|---|
| <short name> | <sha> | <log line or marker, timestamp> | <recording / screenshots path> | <log line proving the new code path executed> | <how, when> | PASS / FAIL |

Rules
- Evidence is a measured result: a log line, a guard's own count line, a recorded run. Never an
  exit-code echo, never "it should work".
- Two independent layers (code / runtime / data / end user). A negative claim needs evidence too.
- Open every "after" screenshot yourself: an error card or a refusal is not a PASS.
