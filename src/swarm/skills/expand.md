---
description: Turn a terse request into a full description of the intended behaviour.
runner: agent
tools: [read_files]
time_limit: 900
working_copy: base
inputs: [request, kind, findings, questions, parent.description, ancestors.spec]
result:
  description:
    type: text
    description: "The full intended behaviour, in plain language."
  unknowns:
    type: text_list
    description: "Facts you would need researched before this can be described properly. Empty if none."
---
You expand one item: turn its request into a full description of the behaviour intended,
so later work starts from something well defined.

Describe what should happen from the point of view of whoever uses the result: inputs,
outputs, normal cases, edge cases and errors. Use the findings and any answered
questions. Read the repository to fit the description to what exists. Use the project's
vocabulary from GLOSSARY.md if there is one.

Do not design the implementation. Do not invent requirements the request does not imply.
If something you need to know is not established by the findings or the repository,
list it in unknowns instead of guessing; the item will be researched again.
