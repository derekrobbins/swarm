# A finding needs a source and a verbatim quote that Swarm checks

Research must establish facts from the codebase or the web and may not rest on what a model remembers from training, yet the local models Swarm targets can state remembered or invented claims with confidence and attach plausible citations. We decided that a finding is a claim together with its source (a file and lines, or a URL) and a verbatim quote from that source, and that Swarm itself confirms the quote appears in the source, discarding any finding that fails. The check is mechanical, costs no model call, and makes "backed by evidence" something a requirement can rely on.

## Considered Options

- **Instruct the research worker to cite sources, and trust it**: rejected because a fabricated citation looks the same as a real one.
- **A second worker judges whether each finding is supported**: rejected as the gate because it is another model's opinion; it would not be deterministic.

## Consequences

A true claim that the worker cannot pin to an exact quote is lost, so research results will be narrower than what the model "knows". The check proves the quote exists in the source, not that the claim follows from it; that judgment still belongs to later work on the item. Web sources must be fetched and kept so the quote can be checked against what was actually retrieved.
