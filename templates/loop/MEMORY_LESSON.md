# Memory lesson format (pattern)

Lessons live in a memory folder: ONE fact per file, plus ONE index file that is loaded every
session. The index stays short; detail lives in the topic files and is read only when relevant.

## Topic file: `<short-slug>-<mmdd>.md`
```markdown
---
name: <short title>
description: <one line: what went wrong + the rule that prevents it>
type: feedback | project | reference
---
**What happened:** <one or two sentences, measured facts only>
**Why:** <the root cause, not the symptom>
**How to apply:** <the concrete check or habit, phrased so a brief can quote it>
```

## Index file: `MEMORY.md`
```markdown
## <area heading>
- [<title> (<date>)](<slug>-<mmdd>.md) — <one-line hook: the failure + the rule>
- [-> sub-index: <area>](memory-index-<area>.md) — read before working in this area
```

Rules
- One fact per file; never merge two lessons into one file.
- The index line must carry the rule itself, so the index alone prevents the repeat.
- When an area grows past ~10 lines, move its lines into a sub-index file and leave one pointer line.
- Phrase lessons generically (the class of failure), never as one incident's details.
- No secrets, hostnames, customer data or credentials in a lesson.
