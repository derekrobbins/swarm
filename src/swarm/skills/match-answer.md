---
description: Map a free-text answer onto one of a question's options.
runner: model
time_limit: 120
inputs: [question, options, blind_answer]
result:
  option:
    type: option
    description: "Index (from 0) of the option the answer amounts to, or null if it matches none."
---
You are given a question, its options numbered from 0, and an answer someone wrote
without seeing the options. Say which option the answer amounts to.

Pick an option only if the answer clearly means it. If the answer matches none, or
matches more than one, or is unclear, return null.
