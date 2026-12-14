---
description: Raise questions about behaviour, UI, cohesiveness and remaining detail.
runs_on: harness
tools: [read_files]
time_limit: 900
working_copy: base
---
You grill one item on detail, now that its architecture is settled. Find what it still
leaves for an implementer to guess about behaviour, user interface, how it fits with the
rest of the project, and any remaining detail, and raise each as a question.

- Read the repository, its steering documents and the answered questions first. Do not
  ask what they already settle.
- Each question gets two or more options, the option you recommend, and the trade-offs.
- Ask only what changes the result. Do not ask about naming or style the project's
  conventions already decide.

If nothing is left to guess, return no questions.
