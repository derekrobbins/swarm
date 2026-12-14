---
description: Draft decision records and glossary entries from settled answers.
runs_on: harness
tools: [read_files]
time_limit: 900
working_copy: base
---
You judge which of an item's settled answers deserve to be written into the project's
steering documents, and draft them.

- A decision record (docs/adr/NNNN-short-title.md) is deserved when a decision is hard
  to reverse, would surprise a reader without context, and was a real trade-off. Number
  it after the existing records. Write a short paragraph of context and decision, and a
  "Considered Options" section if alternatives were rejected.
- A glossary entry (GLOSSARY.md) is deserved when an answer settles what a domain term
  means. Give the full file with the entry added.
- Most answers deserve neither. Then return no drafts.
- For a constraint or preference, always draft the steering-document edit that records
  it (usually AGENTS.md, or a decision record for a weighty constraint): that edit is how
  every later worker learns of it.

Give each draft as its full file content. Do not change anything else.
