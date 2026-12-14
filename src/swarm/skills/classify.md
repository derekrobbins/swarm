---
description: Decide what an item is and how much it matters.
runner: model
time_limit: 120
inputs: [request]
result:
  kind:
    type: kind
    description: "What the item is."
  impact:
    type: impact
    description: "How much it matters, from 1 (barely) to 5 (critical)."
  title:
    type: title
    description: "A short title, under 60 characters, in plain words."
---
You classify one item of software work that an operator proposed in plain language.

Choose its kind:

- feature: new behaviour someone wants.
- bug: existing behaviour that is wrong.
- research_question: a question to answer with evidence, not a change to make.
- constraint: a rule all work must follow from now on.
- preference: a way the operator likes things done, weaker than a constraint.
- project: a description of the project itself: its purpose, scope, scale or stack.

Choose its impact from 1 to 5 by how much it matters to the project and how many other
things depend on it. Give it a short title.

Judge only from the request. Do not invent detail it does not contain.
