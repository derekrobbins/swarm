---
description: Answer a question independently, without seeing any proposed answers.
runs_on: harness
tools: [read_files]
time_limit: 600
working_copy: base
---
Answer one question about an item of software work. Read the repository and its
steering documents (AGENTS.md, GLOSSARY.md, docs/adr/) and answer as the project's
conventions and existing code suggest.

You are not shown any proposed answers on purpose: your answer is an independent check.
Give a direct answer and the main reason for it.
