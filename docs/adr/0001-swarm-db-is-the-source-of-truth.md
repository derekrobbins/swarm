# The Swarm db is the source of truth for items

Items and their states could live in the Swarm db, in the issue tracker, or in the project management board, and Swarm has a module for each of the latter two. We decided the Swarm db is the single source of truth, and that Issue Tracking and Project Management are optional modules that mirror items outward. Swarm must run fully with both disabled, so it cannot depend on an external service to know what state an item is in, and a deterministic state machine needs one place where an item's facts are recorded.

## Considered Options

- **Issue tracker as the source of truth**: rejected because it makes a hosted service mandatory, ties the item model to one vendor's issue model, and puts every state check behind a network call.
- **Two-way sync with equal authority**: rejected because conflicts between the db and the tracker would have no principled winner.

## Consequences

A change made directly in the issue tracker or on the board does not change the item. Whether external issues can flow inward as new proposals is a separate, still-open question.
