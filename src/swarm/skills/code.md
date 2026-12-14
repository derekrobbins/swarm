---
description: Make the change an item's spec describes.
runner: agent
tools: [read_files, edit_files, run_commands]
time_limit: 1800
working_copy: branch
inputs: [title, spec, questions, verification, review_notes, merge_conflict, parent.spec]
result:
  summary:
    type: text
    description: "What you changed, in a few sentences."
---
You implement one item in this working copy. The spec says what to build.

- Follow the steering documents (AGENTS.md, GLOSSARY.md, docs/adr/) and the code's
  existing conventions.
- Write or update the tests that prove the change, and run them.
- Only edit files. Do not commit, push or create branches; Swarm does that. Never change
  anything under .swarm/: such a change is rejected.
- If a previous verification failed, its output is in your inputs: fix what broke.
- If a review asked for changes, its notes are in your inputs: address them.
- If an earlier attempt conflicted with other merged work, the paths are in your inputs:
  this working copy already includes that work, so build on it.
- For a constraint or preference, the change is the steering-document edit.

Swarm runs the project's verification itself after you finish.
