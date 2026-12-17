---
status: accepted; supersedes the "web framework and a built front end" option of ADR 0016
---

# The web UI is a statically exported Next.js app over an internal JSON API

ADR 0016 rejected a built front end to avoid a Node toolchain. We now build the web UI with Next.js (TypeScript, Tailwind, shadcn/ui) in `web/`, statically exported into `src/swarm/web/static/` and served by the same standard-library server, which answers internal JSON endpoints under `/api/` in place of server-rendered HTML. Every user already installs Node for Pi, so the toolchain costs a build step rather than a new prerequisite, and a component framework gives a coherent, responsive interface that hand-written strings did not. The rest of ADR 0016 stands: the UI is core, `swarm run` serves it in one process, the Host, origin and token checks are unchanged, and it builds every form from the state machine's command definitions, which the API includes in its payloads.

## Considered Options

- **A Next.js server started by `swarm run`**: rejected because it is a second process and a second place to enforce the security checks, and puts Node in the runtime.
- **Tailwind through its standalone CLI with server-rendered pages**: rejected in favour of a component framework for the whole interface.
- **Committing the built files**: rejected because they go stale and bloat diffs; `install.sh` builds them instead.

## Consequences

- `install.sh` runs `npm ci` and `npm run build` in `web/` before installing. The output is not committed; without it the server answers with a page saying to run `install.sh`.
- A static export cannot know project names or item numbers, so pages are addressed by query string (`/project?name=app`, `/item?project=app&n=3`). Earlier `/p/...` addresses no longer resolve.
- Commands answer JSON (`{"ok": true}` or `{"error": "..."}`) instead of redirecting; a request without the session cookie, when a token is configured, answers 401.
- The content security policy stays as strict as before. An exported page needs its own inline scripts, so when the server sends an exported HTML file it allows exactly those, by their SHA-256 hashes, and nothing else inline.
- The `/api/` endpoints remain internal and may change; `swarm status --json` and `swarm history --json` stay the interface for scripts.
