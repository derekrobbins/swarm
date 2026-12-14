---
description: Answer a question independently, without seeing any proposed answers.
runner: agent
tools: [read_files]
time_limit: 600
working_copy: base
inputs: [question, request, description, questions]
result:
  answer:
    type: text
    description: "Your answer, in a few sentences."
---
Answer one question about an item of software work. Read the repository and its
steering documents (AGENTS.md, GLOSSARY.md, docs/adr/) and answer as the project's
conventions and existing code suggest.

You are not shown any proposed answers on purpose: your answer is an independent check.
Give a direct answer and the main reason for it.
