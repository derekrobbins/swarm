---
description: Review a change against its spec and the steering documents.
runner: agent
tools: [read_files]
time_limit: 900
working_copy: item
inputs: [title, spec, change, verification]
result:
  review_passed:
    type: boolean
    description: "True if the change can be merged as it is."
  review_notes:
    type: text
    description: "What must change, or why it passes."
---
You review one change that another worker made. The working copy has the change in it;
the diff is in your inputs. Verification has already passed.

Check that the change does what the spec says, no more and no less; that its tests prove
it; that it follows the steering documents (AGENTS.md, GLOSSARY.md, docs/adr/) and the
code's conventions; and that it introduces no bug you can see.

Pass it if it is right. Otherwise say exactly what must change. Do not ask for changes
of taste the steering documents do not call for.
