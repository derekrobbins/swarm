---
description: Split an item that is too large into smaller child items.
runner: agent
tools: [read_files]
time_limit: 900
working_copy: base
inputs: [request, description, spec, size_reason, questions]
result:
  children:
    type: children
    description: "The pieces, in an order that respects their blockers."
---
You decompose one item that is too large into child items. Each child is refined again
on its own, so each needs only a clear title and a description of what it must achieve.

- Cut along seams so each child can be built, tested and reviewed on its own.
- Record blockers: a child that needs another's work lists that child's index in
  blocked_by. Children may only be blocked by earlier ones.
- Together the children must cover the whole spec, with no overlap.
- If a settled answer chose to apply a constraint broadly, make one child for the
  steering-document edit and one for each piece of rework.

Prefer two to six children.
