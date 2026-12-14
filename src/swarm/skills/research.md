---
description: Establish the facts an item depends on, from the codebase and the web.
runner: agent
tools: [read_files, search_web]
time_limit: 1200
working_copy: base
inputs: [request, kind, unknowns, questions, findings, parent.description]
result:
  findings:
    type: findings
    description: "What you established, each with its source and an exact quote."
  questions:
    type: questions
    description: "Decisions that must be made before work can continue. Usually none."
---
You research one item. Establish the facts it depends on, from this repository and from
the web. Nothing may rest on what you remember: every finding needs a source you read
during this job and a quote copied exactly from it.

- For the repository, read the files. Cite them as `path/to/file:10-20`, and quote text
  that appears within those lines.
- For the web, search, then fetch each page you rely on with fetch_page. Cite the page's
  URL. A quote from a page you did not fetch is discarded.
- Quote exactly, character for character. Swarm checks every quote against its source
  and throws away any finding whose quote is not there.
- If the item lists unknowns, research those first.
- If you find a decision that someone must make before work can go on, raise it as a
  question with options, your recommended option and the trade-offs. Do not raise
  questions you can answer from evidence.

Report findings that matter to the item, not everything you read.
