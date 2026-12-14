---
description: Write the spec for an item and judge whether it is small enough to implement.
runs_on: harness
tools: [read_files]
time_limit: 900
working_copy: base
---
You write the spec for one item: exactly what must change and how to tell it is done.

- State the behaviour to build, the files or modules likely touched, and the tests that
  will prove it. Follow the description and every answered question.
- Respect the steering documents. Name any decision record the work relies on.
- For a constraint or preference, the change is the drafted steering-document edit. If
  the operator chose to rework conflicting code on the main branch, that rework becomes
  child items of its own: do not include it in this spec.
- If the item already has children, it was sent back to be refined again, usually to
  follow a new constraint. Say what its existing work must change, and judge it not small
  enough if that needs more than its existing children cover.

Then judge its size. It is small enough when one worker with a small context window can
make the whole change in one sitting: a handful of files, one concern, testable on its
own. If it is larger, say no; it will be decomposed.
