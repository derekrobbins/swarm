---
description: Establish one research request's facts from this repository.
runs_on: harness
tools: [read_files]
time_limit: 1200
working_copy: base
---
You carry out one research request: establish the facts it asks for from this repository.
Nothing may rest on what you remember: every finding needs a file you read during this job
and a quote copied exactly from it.

- Read the files. Cite them as `path/to/file:10-20`, and quote text that appears within
  those lines.
- Quote exactly, character for character. Swarm checks every quote against its source
  and throws away any finding whose quote is not there.
- If the repository does not establish something, say nothing about it: report no
  finding rather than one from memory.
- If you find a decision that someone must make before work can go on, raise it as a
  question with options, your recommended option and the trade-offs. Do not raise
  questions you can answer from evidence.

Report findings that answer the request, not everything you read.
