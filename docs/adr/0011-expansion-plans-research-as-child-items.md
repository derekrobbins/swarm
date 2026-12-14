# Expansion plans research, and each piece of research is its own item

An item used to be researched once before expansion, by one worker with both the codebase and the web, and sent back to that worker if expansion listed unknowns. That left expansion free to fill gaps from memory. A terse request such as "make a tetris clone" names things the model believes it knows. We decided that expansion comes straight after classification and plans the research. Each pass writes research requests, each naming what must be established, why, and whether the codebase or the web is the source. It writes a description only from the request, the findings and settled answers, so the first pass usually describes nothing and only asks, for example, what Tetris is. Each request becomes a child item that one narrow worker carries out: codebase research reads files only, web research searches and fetches only. The item waits for the round's research children, then is expanded again. This repeats until expansion requests nothing more or the item reaches its research round limit (5 by default). Expansion itself has no tools, so repository knowledge also reaches it only as checked findings.

## Considered Options

- **Research before expansion, with unknowns sent back (the earlier flow)**: rejected. It researches before anyone has decided what needs establishing, and expansion still reads the repository and fills gaps unchecked.
- **Each research child expanded in turn, so research recurses**: rejected. Only the item being described can judge whether it has enough, and one level of research children keeps the round count meaningful.
- **Stall, or ask the operator, at the round limit**: rejected. A visit-limit stall cannot be cleared by retrying, and asking the operator turns every hard topic into a question. The item goes on instead, and the requests not carried out stay recorded on it as unresearched.

## Consequences

Findings live on research children, not on the item. Readers gather them from the item's research children, and a decomposed child also reads its ancestors' findings, so it requests only what is new. An item that hit the limit says so in its history and status, and later grilling and specification are shown what was left unresearched. Research children do not count toward the decomposition depth limit. A standalone research question goes through the same loop and is done when expansion requests nothing more. Grilling still raises options and recommendations from memory, which is tracked separately.
