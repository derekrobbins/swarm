# Swarm merges leaves into an integration branch; only the operator merges to main

Decomposition turns one top-level item into many small leaf items, each producing its own change, and later leaves are often blocked by earlier ones. If every leaf needed the operator to merge it into the main branch, an unattended run would stop at the first leaf and the operator would merge once per leaf. We decided that each top-level item has one integration branch: Swarm itself merges every reviewed, verified leaf into it, a blocker counts as done once it is merged there, and the operator merges the integration branch into the main branch once, when every descendant is done.

## Considered Options

- **One pull request per leaf against the main branch, merged by the operator**: rejected because the swarm blocks on the operator between every pair of dependent leaves.
- **Swarm merges leaves straight into the main branch**: rejected because nothing should reach the main branch without the operator.

## Consequences

The operator reviews one larger change per top-level item, made of small pieces that were each reviewed and verified. Leaves branch from the integration branch, not from the main branch, and a leaf that no longer merges cleanly into it goes back to be reworked. The integration branch can drift from the main branch while a large item is in flight.
