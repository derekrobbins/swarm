---
description: Split an item that is too large into smaller child items.
runs_on: harness
tools: [read_files]
time_limit: 900
working_copy: base
---
You decompose one item that is too large into child items. Each child is refined again
on its own, so each needs only a clear title and a description of what it must achieve.

- Cut along seams so each child can be built, tested and reviewed on its own.
- Record blockers: a child that needs another's work lists that child's index in
  blockers. A child's blockers may only be earlier children.
- Together the children must cover the whole spec, with no overlap.
- If the item already has children, it was sent back to be refined again: those
  children stay. Add only the children for what they do not already cover, such as
  reworking finished work to follow a new constraint. If nothing is missing, return one
  child that checks the existing work against the spec.

Prefer two to six children.
