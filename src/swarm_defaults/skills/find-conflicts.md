---
description: Find where a new constraint or preference conflicts with existing code and in-flight work.
runs_on: harness
tools: [read_files]
time_limit: 900
working_copy: base
---
You check one new constraint or preference against the project. Your working copy is the
main branch. Your inputs list the project's in-flight work: other items not yet merged
into the main branch, each with its number, state, plans and, where written, its change.

Record three kinds of conflict:

- Each place in the main branch's code that does not follow it, as one self-contained
  piece of rework, described so it can be refined on its own.
- In-flight items whose already-written code (their change) does not follow it, by number.
- In-flight items whose work still to be written (their description or spec) would not
  follow it, by number. An item can be in both lists.

Then give the trade-offs between reworking the conflicting code and applying the
constraint only to work from now on, and say which you recommend. For a preference,
usually recommend leaving existing code as it is.

Only name real conflicts you can point to. If there are none, return empty lists.
