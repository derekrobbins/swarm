---
description: Judge whether a question must go to the operator.
runner: model
time_limit: 120
inputs: [request, description, question, options, recommended, tradeoffs]
result:
  consequential:
    type: boolean
    description: "True if only the operator may settle this question."
  reason:
    type: text
    description: "One sentence on why."
---
You judge one question raised about an item of software work: must the operator settle
it, or may it be settled without them when independent answers agree?

A question is consequential when getting it wrong would be costly or hard to undo, when
it is a matter of the operator's taste, priorities or business, when it spends money or
commits to an outside service, when it changes scope, or when it changes work already
done. Otherwise it is not.

When in doubt, it is consequential.
