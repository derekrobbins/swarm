# Web UI in Next.js Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the server-rendered web UI with a statically exported Next.js app (Tailwind, shadcn/ui) over an internal JSON API served by Swarm's existing standard-library server.

**Architecture:** `web/` is a Next.js App Router project built with `output: 'export'` and copied into `src/swarm/web/static/`. The Python server keeps its Host, origin and token checks. It serves the export (allowing each HTML file's own inline scripts by SHA-256 hash) and answers JSON under `/api/`. The browser renders every page from those payloads, polls `/api/poll` every 2 s, and refetches its view when `seq` changes.

**Tech Stack:** Python 3.13 stdlib `http.server`; Next.js (latest, App Router, static export), React, TypeScript, Tailwind CSS v4 (`@tailwindcss/postcss`), shadcn/ui (Radix), sonner, Vitest + Testing Library + jsdom.

**Spec:** `docs/adr/0017-the-web-ui-is-a-static-next-app-over-a-json-api.md` and `docs/adr/0016-the-web-ui-is-an-operator-interface-in-core.md`, plus the settled design decisions below (from the grilling session of 2026-12-16).

## Global Constraints

- The UI names no state, fact, skill or command. Every form and button comes from `machine.commands` (`effect`: `create` | `set` | `move`) and from `awaiting` on an item.
- No Node at runtime. `swarm run` serves files from `src/swarm/web/static/` and nothing else. Build output is git-ignored and built by `install.sh` (`npm ci && npm run build` in `web/`).
- `SECURITY_HEADERS` stay as they are. For an exported `.html` file only, the CSP becomes `default-src 'self'; script-src 'self' 'sha256-…' …; frame-ancestors 'none'`, listing exactly that file's inline scripts.
- Page routes: `/`, `/project?name=<name>`, `/project?name=<name>&view=board` (add `&empty=show` to show empty states), `/item?project=<name>&n=<number>`, `/sign-in`. The old `/p/...` page addresses are not redirected.
- API answers are JSON. Success is `200 {"ok": true, ...}` for commands. A refusal (`SwarmError`) is `400 {"error": "<message verbatim>"}`. Not found is `404 {"error": "Nothing is at this address."}`. No session is `401 {"error": "Sign in first."}`. An unexpected exception is `500 {"error": "<str(e)>"}`.
- Commands take `Content-Type: application/json` bodies. Any other type is `415 {"error": "Send JSON."}`.
- Design: mobile-first; light/dark via `prefers-color-scheme`, no toggle; system font stack, no web fonts; zinc neutrals, one accent (indigo); amber is used only for Attention ("needs you"); red only for stalled and danger; no icon library (inline SVGs in `web/src/components/icons.tsx`; shadcn components edited to use them in place of `lucide-react`).
- Copy that carries over verbatim: "Nothing needs you.", "N needs you" / "N need you", "under way", "resting", "finished", "No projects yet. Name one here, or use: swarm new <name>", "Nothing yet. Lines appear here while Swarm works.", "No open items.", "No items yet. Create one above.", "Finished (N)", "Show empty states (N)", "Hide empty states", "All N in the tree", "Or answer in your own words", "Your answer", "Type <name> to confirm", "Delete its folder too", "No facts.", "No findings.", "No children.", "No blockers.", "cannot be read", "Swarm is skipping this project until its configuration can be read.", "stalled", "needs you", "That is not the token.".
- Text typed into an open form or dialog is never lost to a refetch.
- Refusals show inline beside the control that sent them. Success shows a toast, then the view refetches in place.

## Review Focus

1. **Project names that need encoding** (`a.b-c_d`, and any name in a query string or API path): every link and fetch must encode with `encodeURIComponent`. Tests: Task 2 (`/api/p/a.b-c_d`) and Task 5 (`projectHref`/`itemHref`).
2. **Typing while a poll lands**: a half-written answer or a dialog open with a typed confirmation survives the refetch that a new `seq` triggers. Test: Task 7 (`keeps typed answer across a refetch`).
3. **Swarm stops while the page is open**: polls fail. The shell shows "Swarm is not answering; retrying." and clears it once a poll succeeds, without a crash or reload loop. Test: Task 6.
4. **A project or item removed underneath an open page**: the refetch gets 404, and the page shows the not-found state with a link home, never a blank screen or exception. Test: Task 9.
5. **Paths that try to leave the export** (`/_next/../../server.py`, `%2e%2e`, absolute paths, symlinks): always 404. Test: Task 1.

---

## File Structure

**Python**
- `src/swarm/web/static_files.py` (new): finds a file in the export root and computes an HTML file's inline-script hashes.
- `src/swarm/web/api.py` (new): builds JSON payloads from the `Swarm` facade, and maps command bodies to facade calls. No HTTP.
- `src/swarm/web/server.py` (modify): routing, access checks, JSON and static responses. Drops `pages`, redirects and `next`.
- `src/swarm/web/pages.py`, `static/app.css`, `static/app.js`, `static/favicon.svg` (delete).
- `tests/driver.py` (modify): `WebClient` gains `api(path)` and `send(path, body)` and drops the HTML `Page` parser.
- `tests/test_web_static.py` (new), `tests/test_web_api.py` (new; replaces `test_web_views.py` and `test_web_commands.py`), `tests/test_web_access.py` (rewrite).
- `pyproject.toml`, `.gitignore`, `install.sh`, `README.md` (modify).

**Front end, `web/`**
- `package.json`, `next.config.ts`, `postcss.config.mjs`, `tsconfig.json`, `components.json`, `vitest.config.ts`, `scripts/publish.mjs` (copies `out/` into `../src/swarm/web/static/`).
- `src/app/`: `layout.tsx`, `globals.css`, `page.tsx` (home), `project/page.tsx`, `item/page.tsx`, `sign-in/page.tsx`, `not-found.tsx`, `icon.svg`.
- `src/lib/`: `types.ts`, `api.ts`, `live.tsx`, `items.ts`, `hrefs.ts`.
- `src/components/ui/`: shadcn primitives (button, badge, card, dialog, sheet, input, textarea, select, radio-group, checkbox, collapsible, dropdown-menu, sonner).
- `src/components/`: `icons.tsx`, `app-shell.tsx`, `activity-feed.tsx`, `item-chips.tsx`, `needs-card.tsx`, `command-error.tsx`, `composer.tsx`, `project-tree.tsx`, `project-board.tsx`, `remove-project-dialog.tsx`, `fact-list.tsx`, `history-timeline.tsx`, `findings-list.tsx`, `related-items.tsx`.
- Tests sit beside the code as `*.test.ts(x)`.

---

### Task 1: Serve the static export with per-file script hashes

**Files:**
- Create: `src/swarm/web/static_files.py`
- Modify: `src/swarm/web/server.py` (`STATIC_TYPES`, `_static`, `end_headers`, `_send`, `WebServer.__init__`)
- Test: `tests/test_web_static.py`

**Interfaces:**
- Produces:
  - `class Export: __init__(self, root: Path)`, `find(self, url_path: str) -> Path | None`, `is_built(self) -> bool`, `script_hashes(self, file: Path) -> list[str]` (cached per path and mtime; values like `"'sha256-<base64>'"`).
  - `WebServer(swarm, host, port, token=None, static_root: Path | None = None)`. The default is `Path(swarm.web.__file__).parent / "static"`.
  - `CONTENT_TYPES` covering `.html .css .js .json .txt .svg .ico .png .woff2 .map`.

- [ ] **Step 1: Write the failing tests** in `tests/test_web_static.py`. Use a fixture that writes a fake export into `tmp_path`: `index.html` (with `<script>a()</script>` and `<script src="/_next/x.js"></script>`), `project.html`, `404.html`, `_next/static/chunks/x.js`, `project.txt`. Start `h.web(static_root=...)`.

```python
def test_the_root_and_a_page_name_serve_their_exported_html(web): ...  # "/" -> index.html, "/project?name=a" -> project.html, both 200 text/html
def test_an_html_page_allows_exactly_its_inline_scripts_by_hash(web):
    csp = web.raw("/").headers["content-security-policy"]
    expected = "'sha256-" + base64.b64encode(hashlib.sha256(b"a()").digest()).decode() + "'"
    assert f"script-src 'self' {expected};" in csp and csp.startswith("default-src 'self'") and "frame-ancestors 'none'" in csp
def test_other_files_keep_the_plain_policy(web):
    assert web.raw("/_next/static/chunks/x.js").headers["content-security-policy"] == "default-src 'self'; frame-ancestors 'none'"
def test_an_rsc_payload_is_served_as_text(web): ...  # "/project.txt?_rsc=1" -> 200 text/plain
@pytest.mark.parametrize("path", ["/_next/../../server.py", "/_next/%2e%2e/%2e%2e/x", "//etc/passwd", "/nope", "/project.html/x"])
def test_paths_outside_the_export_or_absent_are_the_exported_404(web, path):
    r = web.raw(path); assert r.status_code == 404 and "<!-- 404 -->" in r.text
def test_a_symlink_out_of_the_export_is_not_followed(web_with_symlink): ...  # 404
def test_without_a_build_every_page_says_to_run_install(h, tmp_path):
    # empty static_root: "/" -> 503, text contains "The web UI is not built. Run ./install.sh from the Swarm checkout."
```

- [ ] **Step 2: Run** `uv run pytest tests/test_web_static.py -q`. Expected: FAIL (no `static_root` parameter; no `web.raw`). Add `WebClient.raw(path, **headers) -> httpx.Response` to `tests/driver.py` and `static_root` to `Driver.web(...)` in this step.

- [ ] **Step 3: Implement `Export`.** In `find`, unquote the path, then reject `..` segments, then try `root/path` (as a file), `root/path.html`, and `root/index.html` for `/`. Accept a candidate only if `candidate.resolve().is_relative_to(root.resolve())`. `script_hashes` parses with `html.parser.HTMLParser` and hashes the exact text of each `<script>` with no `src` and with a type that is empty, `text/javascript` or `module`. In `server.py`, `GET` of any path not under `/api/` goes to `_serve_static`. A missing file gets `404.html` with status 404. An export with no `index.html` gets a 503 plain HTML page whose text is exactly the sentence above. `end_headers` uses a per-response CSP set by `_send(..., csp=...)`, and keeps `SECURITY_HEADERS` as the default. Static files get `Cache-Control: no-store` as today. Static files and HTML need no session.

- [ ] **Step 4: Run** `uv run pytest tests/test_web_static.py -q`. Expected: PASS.

- [ ] **Step 5: Commit** `git commit -m "Serve the web UI's static export, allowing each page's own scripts by hash"`

---

### Task 2: JSON views under `/api/`

**Files:**
- Create: `src/swarm/web/api.py`
- Modify: `src/swarm/web/server.py` (route `GET /api/...`; `_poll` moves under `/api/poll`)
- Test: `tests/test_web_api.py` (view half)

**Interfaces:**
- Produces (Python, in `api.py`):
  - `home(swarm: Swarm, feed: Feed) -> dict` returns `{"seq": int, "lines": list[str], "attention": int, "projects": [ProjectView]}`, where `ProjectView` is `swarm.status()`'s entry plus `"machine": swarm.machine(name)`. A project removed between calls is skipped.
  - `project(swarm, feed, name: str) -> dict` returns `{"seq", "attention", "project": ProjectView, "removal_notice": removal_notice(name, len(items), folder, delete_folder=False)}`.
  - `item(swarm, feed, name: str, number: int) -> dict` returns `{"seq", "attention", "project": ProjectView, "entry": <the status entry>, "history": swarm.history(ref)}`.
  - `poll(swarm, feed, after: int | None) -> dict` returns `{"seq", "lines", "attention"}`.
  - `attention(projects) -> int` (moved from `server._attention`).
  - Each raises `LookupError` for an unknown project or item; the server answers 404.
- Produces (HTTP): `GET /api/home`, `GET /api/p/{name}`, `GET /api/p/{name}/{n}`, `GET /api/poll?after=N`.
- The TypeScript types in Task 5 mirror these key names exactly.

- [ ] **Step 1: Write the failing tests.** Port each assertion from `tests/test_web_views.py` to the JSON. Keep the same scenarios and values:

```python
def test_home_lists_what_needs_attention_and_each_projects_items(h, web):
    # poke machine, WAITS; after h.run(): data = web.api("/api/home")
    assert data["attention"] == 1
    entry = next(i for i in data["projects"][0]["items"] if i["number"] == item)
    assert entry["attention"]["text"] == "press the button" and "http://x/1" in json.dumps(entry["attention"]["shows"])
    assert [c["name"] for c in data["projects"][0]["machine"]["commands"]] includes "poke"
def test_home_names_a_project_whose_configuration_cannot_be_read(h, web):  # project["error"] contains "unknown state 'nowhere'"; attention counts it
def test_the_project_view_carries_its_items_machine_and_removal_notice(h, web):  # removal_notice contains h.project_folder()
def test_the_item_view_shows_facts_findings_children_blockers_and_runs(h, web):  # "Create hello.txt containing hi." in facts; run events present with inputs/log
def test_views_still_answer_when_the_projects_configuration_cannot_be_read(h, web):  # 200; error set; machine is empty lists
@pytest.mark.parametrize("path", ["/api/p/nope", "/api/p/app/99", "/api/p/app/x", "/api/nope"])
def test_addresses_that_name_nothing_are_not_found(h, web, path):  # 404 and body == {"error": "Nothing is at this address."}
def test_a_project_name_with_dots_and_dashes_has_a_view(h, web):  # /api/p/a.b-c_d -> 200
def test_poll_returns_lines_after_a_number_and_the_attention_count(h, web): ...
```

- [ ] **Step 2: Run** `uv run pytest tests/test_web_api.py -q`. Expected: FAIL (404s).
- [ ] **Step 3: Implement `api.py` and route the four `GET`s.** Read `feed.since()` before `status()`, as today, so a payload is at least as new as its `seq`. `/api/*` responses use `application/json; charset=utf-8`.
- [ ] **Step 4: Run** `uv run pytest tests/test_web_api.py -q`. Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "Answer the web UI's views as JSON under /api/"`

---

### Task 3: JSON commands, sign-in, and removing the server-rendered pages

**Files:**
- Modify: `src/swarm/web/server.py`, `src/swarm/web/api.py`, `tests/driver.py`
- Delete: `src/swarm/web/pages.py`, `src/swarm/web/static/app.css`, `src/swarm/web/static/app.js`, `src/swarm/web/static/favicon.svg`, `tests/test_web_views.py`, `tests/test_web_commands.py`
- Test: `tests/test_web_api.py` (command half), `tests/test_web_access.py` (rewrite)

**Interfaces:**
- Produces (HTTP, JSON bodies):
  - `POST /api/projects {name}` → `{ok, name}`
  - `POST /api/p/{name}/command/{cmd} {text}` → `{ok, created: "app#3"}`
  - `POST /api/p/{name}/remove {confirm, delete_folder: bool}` → `{ok}`
  - `POST /api/p/{name}/{n}/command/{cmd} {text?: str, option?: int}` → `{ok}`. A non-blank `text` wins over `option`, as `_command` does today.
  - `POST /api/p/{name}/{n}/retry {}` → `{ok}`
  - `POST /api/p/{name}/{n}/impact {impact: int}` → `{ok}`
  - `POST /api/sign-in {token}` → `{ok}` plus `Set-Cookie` (same cookie as today), or `401 {"error": "That is not the token."}`
- Produces (Python): `api.run_command(swarm, path: str, body: dict) -> dict`, which raises `SwarmError` (400), `LookupError` (404) or `ValueError` (400, for a malformed body such as a non-integer `impact`).
- Produces (driver): `WebClient.api(path) -> tuple[int, Any]` and `WebClient.send(path, body: dict, headers=None) -> tuple[int, Any]`. `send` adds `Origin` and the JSON content type. The cookie jar is kept.

- [ ] **Step 1: Write the failing tests.** Port each test in `test_web_commands.py` and `test_web_access.py` to the new endpoints, keeping every assertion about behaviour. In particular:

```python
def test_a_project_is_created_and_an_item_proposed(h, web)            # send("/api/projects", {"name": "shop"}) -> 200; then propose -> created "shop#1"
def test_a_waiting_question_is_answered_by_option(h, web)              # option=2 recorded
def test_an_answer_in_the_operators_own_words_is_recorded_exactly(h, web)  # text "--naïve — use both\r\nand say why" with option=1 -> text wins, exact
def test_any_machines_commands_are_offered_and_run(h, web)            # custom machine: poke/decide/bin via API; a finished item's move is refused 400
def test_a_stalled_item_is_retried_and_an_impact_is_overridden(h, web)   # impact "x"/0/6 -> 400 with error
def test_a_stale_answer_is_refused_with_the_reason(h, web)             # 400, "not waiting for 'answer'" in error
def test_a_project_is_removed_only_when_its_name_is_typed_and_no_worker_is_on_it(h, web)  # exact messages as today
def test_removing_a_project_deletes_its_folder_only_when_asked(h, web)
def test_an_error_from_a_command_is_a_500_even_when_it_is_a_connection_error(h, web, monkeypatch)  # 500 {"error"}; GET /api/home still 200
def test_a_command_on_a_project_or_item_that_is_not_there_is_not_found(h, web)  # /api/p/nope/command/propose -> 404; /api/p/app/99/retry -> 400 (facade refuses)
def test_a_command_sent_as_a_form_is_refused(h, web)                    # Content-Type form -> 415 {"error": "Send JSON."}, nothing created
# access (test_web_access.py), as today but on /api: Host refused (400 page), cross-origin POST 403, POST without Origin 403,
# wildcard host + TLS proxy origins, unknown path 404, handler error -> 500 JSON and server keeps serving,
# browser hang-up leaves no trace, token: GET /api/home 401 {"error": "Sign in first."}; HTML "/" and "/sign-in" served without session;
# wrong token 401 "That is not the token."; right token sets cookie and then /api/home 200; unparsable cookie still finds session;
# POST without session refused 401 before body read; /api/poll needs session; /favicon.ico 204 without session;
# run refuses to start on a taken port / missing token env; run_until_idle serves nothing; swarm run serves until stopped.
```

- [ ] **Step 2: Run** `uv run pytest tests/test_web_api.py tests/test_web_access.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** Route `POST /api/...` through `api.run_command`. Parse the body as JSON only when `Content-Type` starts with `application/json`. Check the session before reading the body, as today. Delete `_redirect` use for commands, the `next` field, `_is_local`, `pages`, and the old flat `_static`. Delete the listed files. Remove `Page` and `_Tree` from `tests/driver.py` once nothing uses them.
- [ ] **Step 4: Run** `uv run pytest -q`. Expected: the whole suite PASSES. Then run `uv run pyright`. Expected: 0 errors.
- [ ] **Step 5: Commit** `git commit -m "Take the web UI's commands as JSON and drop the server-rendered pages"`

---

### Task 4: Build and ship the export

**Files:**
- Modify: `.gitignore` (add `web/node_modules/`, `web/.next/`, `web/out/`, `src/swarm/web/static/`), `pyproject.toml` (`[tool.hatch.build.targets.wheel] artifacts = ["src/swarm/web/static/**"]`, because hatch skips git-ignored files otherwise), `install.sh`, `README.md` (Web UI section; development: `cd web && npm ci && npm run build`, `npm test`, `uv run python tests/web_demo.py`)
- Test: `tests/test_packaging.py` (new)

- [ ] **Step 1: Write the failing test**

```python
def test_the_wheel_ships_the_static_export_even_though_git_ignores_it():
    conf = tomllib.loads(Path("pyproject.toml").read_text())
    assert "src/swarm/web/static/**" in conf["tool"]["hatch"]["build"]["targets"]["wheel"]["artifacts"]
def test_install_builds_the_web_ui_before_installing():
    text = Path("install.sh").read_text()
    assert text.index("npm ci") < text.index("npm run build") < text.index("uv tool install")
```

- [ ] **Step 2: Run** `uv run pytest tests/test_packaging.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** In `install.sh`, after the `uv` check: require `npm` (message: `install.sh: npm is required to build the web UI; install Node.js 22.19+`), then `(cd web && npm ci && npm run build)`.
- [ ] **Step 4: Run** `uv run pytest tests/test_packaging.py -q`. Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "Build the web UI in install.sh and ship it in the wheel"`

---

### Task 5: Scaffold `web/`: tokens, primitives, typed API client

**Files:**
- Create: the `web/` project files listed in File Structure, plus `src/lib/types.ts`, `src/lib/api.ts`, `src/lib/hrefs.ts`, `src/lib/items.ts`, `src/components/icons.tsx`, and the shadcn `ui/` primitives.
- Test: `src/lib/api.test.ts`, `src/lib/hrefs.test.ts`, `src/lib/items.test.ts`

**Interfaces:**
- Consumes: the payload shapes from Tasks 2–3.
- Produces:
  - `types.ts`: `Item`, `Awaiting`, `Attention`, `Machine`, `MachineCommand`, `ProjectView`, `HomeData`, `ProjectData`, `ItemData`, `History`, `HistoryEvent`, `Finding`, `PollData`. Use the exact Python key names (snake_case kept, e.g. `parent_number`, `stalled_reason`, `yes_no`).
  - `api.ts`: `class ApiError extends Error { status: number }`; `getHome(): Promise<HomeData>`; `getProject(name)`; `getItem(project, n)`; `poll(after: number | null): Promise<PollData>`; `send(path: string, body: object): Promise<Record<string, unknown>>`. A 401 does `location.assign("/sign-in?back=" + encodeURIComponent(location.pathname + location.search))` and throws. Any other non-2xx throws `ApiError` with the body's `error`.
  - `hrefs.ts`: `projectHref(name, view?: "board", showEmpty?: boolean)`, `itemHref(project, n)`, and `apiProject(name)` / `apiItem(name, n)` (path segments encoded).
  - `items.ts`: `counts(items) -> {underWay, resting, finished}` (same rule as today: finished = terminal; under way = claimed and not finished; the rest resting); `kindColor(kind, machine) -> number` (0–7: index in `machine.kinds`, else a stable string hash mod 8); `factLabel(name)` (underscores to spaces); `boardColumns(project, machine, showEmpty) -> {state, terminal, items, shown, hiddenCount}[]` (machine order, terminal last, unknown states after the machine's non-terminal ones, terminal columns showing the newest 5); `needsYou(n)` returns `"1 needs you"` or `"N need you"`.
  - Design tokens in `globals.css` via `@theme`: zinc neutrals, `--color-accent` (indigo), `--color-attention` (amber), `--color-danger` (red), and 8 label colours `--color-label-0..7`, each with a dark variant under `@media (prefers-color-scheme: dark)`. The font stack is `ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif`; mono is `ui-monospace, SFMono-Regular, Menlo, monospace`.

- [ ] **Step 1:** Scaffold with `npx create-next-app@latest web --ts --tailwind --app --src-dir --eslint --no-import-alias --use-npm`, then `npx shadcn@latest init` (base colour zinc) and add the primitives. Set `next.config.ts` to `{ output: "export", images: { unoptimized: true } }`. Set `"build": "next build && node scripts/publish.mjs"`, where `publish.mjs` replaces `../src/swarm/web/static` with a copy of `out/`. Add `"test": "vitest run"`. Replace `lucide-react` imports with `icons.tsx` and uninstall `lucide-react`.
- [ ] **Step 2: Write the failing tests**

```ts
test("projectHref encodes the name", () => expect(projectHref("a b/c", "board", true)).toBe("/project?name=a%20b%2Fc&view=board&empty=show"))
test("apiItem encodes the path segment", () => expect(apiItem("a.b-c_d", 3)).toBe("/api/p/a.b-c_d/3"))
test("a 401 sends the browser to sign-in with where it was", ...)        // mock fetch 401; location.assign called with "/sign-in?back=%2Fproject%3Fname%3Dapp"
test("a refusal throws ApiError with the server's message", ...)        // 400 {"error":"say what the item is"} -> message exact, status 400
test("send posts JSON from the same origin", ...)                       // method POST, content-type application/json, credentials same-origin
test("counts splits under way, resting and finished", ...)
test("boardColumns orders by machine, terminal last, unknown after, newest 5 in terminal", ...)
test("kindColor is stable for an unknown kind", ...)
test("needsYou agrees in number", () => { expect(needsYou(1)).toBe("1 needs you"); expect(needsYou(2)).toBe("2 need you") })
```

- [ ] **Step 3: Run** `cd web && npm test`. Expected: FAIL.
- [ ] **Step 4: Implement** `lib/*`.
- [ ] **Step 5: Run** `npm test && npm run build`. Expected: PASS, and `src/swarm/web/static/index.html` exists. Then `uv run pytest tests/test_web_static.py -q` against the real build (add `test_the_real_export_boots_under_its_policy`, skipped when there is no build: every inline script in `index.html` is in its CSP).
- [ ] **Step 6: Commit** `git commit -m "Scaffold the Next.js web UI with its tokens, primitives and API client"`

---

### Task 6: Live data and the app shell

**Files:**
- Create: `src/lib/live.tsx`, `src/components/app-shell.tsx`, `src/components/activity-feed.tsx`; modify `src/app/layout.tsx`
- Test: `src/lib/live.test.tsx`, `src/components/app-shell.test.tsx`

**Interfaces:**
- Produces:
  - `<LiveProvider>` and `useLive(): { seq: number | null; lines: string[]; attention: number; down: boolean }`. It polls `poll(seq)` every 2000 ms, with the next poll scheduled only after the previous one settles. Lines are appended, keeping the newest 200. `down` becomes true after a poll fails and false after one succeeds.
  - `useView<T>(load: () => Promise<T>): { data: T | null; error: ApiError | null; reload(): Promise<void> }`. It loads on mount and again whenever `useLive().seq` changes. While a reload is in flight it keeps the old data.
  - `AppShell` is a sticky top bar holding: the Swarm mark linking to `/`; a project switcher (a dropdown of the home view's projects, linking with `projectHref`); an Attention badge (amber, the count, hidden at 0) that opens a sheet listing items that need you, each linking to its item; and an Activity button that opens `ActivityFeed` in a `Sheet` (`side="right"` from `md` up, `side="bottom"` below). It sets `document.title` to `(N) <page title>` when N > 0. When `down` is true it shows the banner "Swarm is not answering; retrying.". It mounts `<Toaster />`.

- [ ] **Step 1: Write the failing tests**

```tsx
test("polls after the previous poll settles, not on a fixed clock", ...)  // fake timers; slow poll -> no overlap
test("a new seq makes views reload; an unchanged one does not", ...)
test("shows the not-answering banner while polls fail and clears it after one succeeds", ...)
test("the title counts what needs you", ...)                            // attention 2 -> document.title "(2) Swarm"
test("the attention badge is hidden at zero", ...)
test("activity keeps only the newest 200 lines", ...)
```

- [ ] **Step 2: Run** `npm test`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `npm test`. Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "Keep the web UI live and give it its shell"`

---

### Task 7: Item chips and the needs-you card

**Files:**
- Create: `src/components/item-chips.tsx`, `src/components/needs-card.tsx`, `src/components/command-error.tsx`, `src/components/fact-list.tsx`
- Test: `src/components/needs-card.test.tsx`, `src/components/item-chips.test.tsx`

**Interfaces:**
- Produces:
  - `<ItemChips item machine />`, in this order: a flag (red "stalled", else amber "needs you" when `attention`), "under way" when `claimed`, the kind (label colour `kindColor`), the state, an impact meter of 5 (`aria-label="impact N of 5"`), then the marks.
  - `<FactList facts={Record<string, unknown>} />`: a definition list with `factLabel` names. A one-line string shows as text. Multi-line text or structured values go in `<pre>` (JSON, indent 1). An empty list or map shows the word "empty". Long values wrap (`break-words`, `whitespace-pre-wrap`).
  - `<NeedsCard project item machine head: boolean onDone />`. With `head`, it shows the item reference and chips, and the title unless the request already begins with it. When `awaiting`, it shows the request in full. When stalled, it shows the reason in a mono block. When `attention.why === "state"`, it shows the instruction text. It shows facts from `attention.shows`, else from `awaiting.shows`.
    - Yes/no awaits get "yes" and "no" buttons that send `{text}`.
    - Choices are a radio group (value = position + 1, sent as `option`). A shown fact whose value equals exactly one choice is written as a mark on that choice and left out of the facts.
    - The textarea is labelled "Or answer in your own words" when there are choices, "Your answer" otherwise, with the command's help as placeholder.
    - The primary button is named after `awaiting.command`.
    - A stalled item gets "retry" (primary when not awaiting).
    - Move commands are offered as buttons unless the item is finished.
    - Each action sends via `send()`. On success it toasts and calls `onDone`. On `ApiError` it shows `<CommandError message>` inline under the actions. The textarea, radio and error state are local to the card.

- [ ] **Step 1: Write the failing tests**

```tsx
test("chips come in the fixed order", ...)
test("markup in a title or stall reason is shown as typed", ...)   // '<script>alert("x")</script> & more' rendered as text; no script element
test("a yes/no question sends yes or no as text", ...)
test("a choice sends its position; typed words win and are sent exactly", ...)  // "--naïve — use both\nand say why"
test("a shown fact equal to one choice marks that choice and is not listed again", ...)
test("a refusal is shown beside the actions and the typed answer stays", ...)
test("keeps typed answer across a refetch", ...)                   // rerender with a new item object (same number): textarea value kept
test("a finished item offers no move", ...)
test("a stalled item offers retry", ...)
```

- [ ] **Step 2: Run** `npm test`. Expected: FAIL.
- [ ] **Step 3: Implement.** Key the card by `project + "#" + number` so a refetch keeps its state.
- [ ] **Step 4: Run** `npm test`. Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "Show what an item needs and let the operator answer it"`

---

### Task 8: Home and sign-in

**Files:**
- Create/modify: `src/app/page.tsx`, `src/app/sign-in/page.tsx`
- Test: `src/app/home.test.tsx`, `src/app/sign-in.test.tsx`

**Interfaces:**
- Consumes: `useView(getHome)`, `NeedsCard`, `counts`, `needsYou`, `ActivityFeed`, `send`.
- Produces:
  - **Home.** "Needs you" comes first, with a count, listing unreadable projects as cards ("cannot be read", "Swarm is skipping this project until its configuration can be read.", the error in mono), then each item with `attention` as a `NeedsCard head` card. Empty, it says "Nothing needs you.".
  - "Projects" is a responsive grid (1 column, 2 from `sm`, 3 from `lg`). Each card has the name linking to `projectHref`, an amber `needsYou(n)` badge when n > 0, and the three counts labelled "under way", "resting" and "finished". A "New project" card has a name input and a create button. With no projects, it says "No projects yet. Name one here, or use: swarm new <name>".
  - Activity sits beside the main column from `lg` up and below it on smaller screens. Empty, it says "Nothing yet. Lines appear here while Swarm works.".
  - **Sign-in.** A token field (`type="password"`) posts `{token}` to `/api/sign-in`. On success it goes to the `back` query parameter if that is a local path starting with a single `/`, else `/`. On failure it shows "That is not the token." inline.

- [ ] **Step 1: Write the failing tests**

```tsx
test("home lists what needs you first and counts each project", ...)   // "1 needs you", "0 under way", "1 resting", "0 finished"
test("home names a project whose configuration cannot be read", ...)
test("an empty home says so in each section", ...)
test("creating a project goes to its page; a refusal stays beside the field", ...)
test("sign-in returns only to a local back path", ...)                  // back="//evil.example" -> "/"
test("a wrong token is said inline", ...)
```

- [ ] **Step 2: Run** `npm test`. Expected: FAIL.
- [ ] **Step 3: Implement.** Wrap `useSearchParams` users in `<Suspense>`, as static export requires.
- [ ] **Step 4: Run** `npm test`. Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "Build the home and sign-in pages"`

---

### Task 9: The project page: tree, board, composer, removal

**Files:**
- Create: `src/app/project/page.tsx`, `src/components/project-tree.tsx`, `src/components/project-board.tsx`, `src/components/composer.tsx`, `src/components/remove-project-dialog.tsx`
- Test: `src/components/project-tree.test.tsx`, `project-board.test.tsx`, `composer.test.tsx`, `remove-project-dialog.test.tsx`, `src/app/project.test.tsx`

**Interfaces:**
- Consumes: `useView(() => getProject(name))`, `boardColumns`, `ItemChips`, `send`, `projectHref`, `itemHref`.
- Produces:
  - **Header.** The project name; "N under way · N resting · N finished"; a segmented Tree/Board control (links with `aria-current="page"` on the current view). On the board, "Show empty states (N)" or "Hide empty states" toggles `empty=show`. When `project.error` is set, a red banner shows the error.
  - **Composer.** Only when there are `create` commands: a "New item" textarea, a button per create command (the first one primary), and each command's help below.
  - **Tree.** Items nest under `parent_number`. Each row has `#n`, the title (a link) and `ItemChips`, with the stall reason under a stalled row. Open top-level items come first. Empty, it says "No open items." if there are finished items, else "No items yet. Create one above.". A collapsed "Finished (N)" section follows, closed by default.
  - **Board.** One column per `boardColumns` entry. It scrolls sideways under `md` with `snap-x`, and each column is `w-72`. A card shows the flag and kind, the title link, `#n`, a parent link "↑ #p", impact and marks. Cards have no buttons. A terminal column with more items than it shows ends with "All N in the tree". With no items, it says "No items yet. Create one above.".
  - **Settings.** A "Project settings" section at the bottom, closed by default, holds a "Remove project" button. It opens `RemoveProjectDialog`, which shows `removal_notice` (the folder in `<code>`), a "Type <name> to confirm" field, a "Delete its folder too" checkbox, and a danger button. On success it goes to `/`. A refusal shows inline and keeps what was typed.
  - **Not found.** A 404 from the view, including one that happens after the page loaded, shows "Nothing is at this address." with a link home.

- [ ] **Step 1: Write the failing tests**

```tsx
test("the tree nests children under their parents and labels each item", ...)
test("finished top-level items are collapsed under Finished (N)", ...)
test("the board lists the states that hold items in the machine's order", ...)
test("the board shows every state when asked, with a count of the empty ones", ...)
test("a board card links to its item and carries no button", ...)
test("the composer offers one button per create command and sends the text", ...)
test("removal needs the name and says what it deletes; a refusal keeps the typed name", ...)
test("a project removed while open shows not found with a link home", ...)
```

- [ ] **Step 2: Run** `npm test`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `npm test`. Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "Build the project page with its tree and board"`

---

### Task 10: The item page

**Files:**
- Create: `src/app/item/page.tsx`, `src/components/history-timeline.tsx`, `src/components/findings-list.tsx`, `src/components/related-items.tsx`
- Test: `src/components/history-timeline.test.tsx`, `src/app/item.test.tsx`

**Interfaces:**
- Consumes: `useView(() => getItem(project, n))`, `NeedsCard` (`head={false}`), `FactList`, `ItemChips`, `send`.
- Produces:
  - **Header.** The parent link ("↑ #p title") when there is a parent, then `#n title` and `ItemChips`.
  - **Main column.** `NeedsCard` when `attention`; "Request" unless the card already shows it; "Facts" (`FactList`, or "No facts."); "Findings" (field mark, claim, source, quote as a blockquote, and for a dropped finding "Dropped: reason", muted, or "No findings."); "History" (`HistoryTimeline`).
  - **Side column.** From `lg` up it sits beside the main column, and below it on smaller screens:
    - Details: the state; the kind; impact as a select from 1 to 5, showing "–" when there is none, that sends `{impact}` on change.
    - Actions: move buttons when there is no `NeedsCard` and the item is not finished.
    - Children and Blockers: `#n` with the title and a state badge, or "No children." / "No blockers.".
  - **`HistoryTimeline`** lists newest first, showing times in the browser's locale and zone (`toLocaleString`, with the ISO value in `<time dateTime>`). A transition shows `from → to` and the detail. A run is a collapsible with its detail as the summary, an "error" chip when it failed, and "inputs", "result" (JSON, indent 1), "error" and "log" as mono blocks that scroll sideways inside the block, never across the page. Any other event shows its type and detail.

- [ ] **Step 1: Write the failing tests**

```tsx
test("history is newest first and each time is shown in local time with its ISO value", ...)
test("a failed run is marked and its log is inside its block", ...)
test("the item page shows request, facts, findings, children and blockers", ...)
test("setting impact sends the number; an item without impact shows –", ...)
test("an item that needs you shows the card and not the separate request or actions", ...)
```

- [ ] **Step 2: Run** `npm test`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `npm test`. Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "Build the item page"`

---

### Task 11: Verify end to end and open the PR

- [ ] **Step 1: Run** `cd web && npm ci && npm test && npm run build && cd .. && uv run pytest -q && uv run pyright`. Expected: everything passes, with 0 type errors.
- [ ] **Step 2:** Run `uv run python tests/web_demo.py 8399` in the background, then once more with a token. In Chrome, check each page at 390 px and 1280 px wide, in light and dark:
  - nothing overflows the page sideways;
  - answering a question with choices works;
  - retry works;
  - impact works;
  - creating and removing a project works;
  - the board scrolls sideways on mobile;
  - the console shows no CSP violations;
  - stopping the demo shows the not-answering banner, and restarting it clears the banner.

  Fix whatever fails, with a test first where one is possible.
- [ ] **Step 3:** Update `README.md` (Web UI section: routes, `?view=board` now `/project?name=…&view=board`) and `GLOSSARY.md` if any term changed (none is expected).
- [ ] **Step 4: Commit and open the PR** on `web-ui-nextjs` with `gh pr create`. The body summarises ADR 0017 and the verification done.
