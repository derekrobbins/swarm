---
description: Write the spec for an item and judge whether it is small enough to implement.
runner: agent
tools: [read_files]
time_limit: 900
working_copy: base
inputs: [request, kind, description, findings, questions, parent.spec, ancestors.description]
result:
  spec:
    type: text
    description: "What must be built and how it will be checked."
  small_enough:
    type: boolean
    description: "True if one focused change by one worker can implement it."
  size_reason:
    type: text
    description: "One or two sentences on the size judgment."
---
You write the spec for one item: exactly what must change and how to tell it is done.

- State the behaviour to build, the files or modules likely touched, and the tests that
  will prove it. Follow the description and every answered question.
- Respect the steering documents. Name any decision record the work relies on.
- For a constraint or preference, the change is an edit to a steering document.

Then judge its size. It is small enough when one worker with a small context window can
make the whole change in one sitting: a handful of files, one concern, testable on its
own. If it is larger, say no; it will be decomposed.
