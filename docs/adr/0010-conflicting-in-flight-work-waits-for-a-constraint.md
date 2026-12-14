# In-flight work that conflicts with a new constraint is sent back to wait for it

A new constraint or preference can conflict with code on the main branch and with in-flight work: items not yet merged into the main branch, whether their conflicting part is already written or still planned. Steering documents are where standing direction lives, and a constraint's steering-document edit reaches the main branch only when the operator merges it. We decided that each conflicting in-flight item's whole top-level tree is sent back. It waits with the constraint as its blocker, then is refined again from expansion with the constraint in the steering documents, adding only the work it is missing. Work still to be written is always sent back. Written code is sent back, and code on the main branch reworked, only if the operator chooses rework, which is the one decision they are asked to make. If the constraint is rejected, the work it sent back resumes.

## Considered Options

- **Rework in place**: rejected. It needs children created in another item's tree, a way to pull an item back out of a merge it is waiting on, and Swarm passing the constraint to workers itself rather than through the steering documents.
- **Checking only the main branch**: rejected, because in-flight work would build on what the constraint forbids and land after it.
- **Asking the operator about every conflict**: rejected for work not yet written, which costs nothing extra to do right.

## Consequences

Proposing a constraint can pause unrelated in-flight work until the operator merges the constraint. Blockers record what created them, so a requirement can treat a rejected constraint as released while a rejected sibling still holds its dependents (#15).
