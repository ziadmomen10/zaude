# AUDIT_<topic>.md (independent no-narrow audit)

The auditor is a fresh agent or another model. It is given ONLY:
1. the rule (below), and
2. the diff of the exact head (`git diff <base>..<head>`).
Never the builder's reasoning, notes or conclusion: an auditor handed the builder's
hypothesis tends to confirm it.

## The rule the auditor applies
A change is NARROW if it adds any of: a hold, a refusal, a block, a regex or keyword
classifier, a canned or code-built message, an answer template, a per-case cap, a
command/phrase list, or a more restrictive "safe default"; or if it fixes one row,
one stack, one phrasing or one test case instead of the whole class.
A change is acceptable only if it REMOVES a rule or gives the AI a SERVER FACT
(state the system itself wrote or verified, not text a model produced), and covers
its whole class.

## Output (the push gate reads these two lines verbatim)
AUDITED HEAD: <full 40-char sha>
VERDICT: <n> NARROW

## Findings (one per NARROW item)
| # | file:line | what it adds | why it is narrow | the remove-or-server-fact alternative |
|---|---|---|---|---|

The main session never edits this file or overrules a finding itself. A NARROW item
is fixed (or removed) and the new head is audited again.
