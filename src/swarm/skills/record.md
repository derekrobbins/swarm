---
description: Draft decision records and glossary entries from settled answers.
runner: agent
tools: [read_files]
time_limit: 900
working_copy: base
inputs: [request, description, questions]
result:
  drafts:
    type: files
    description: "Complete contents of each new or changed steering document. Empty if none are deserved."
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

Give each draft as its full file content. Do not change anything else.
