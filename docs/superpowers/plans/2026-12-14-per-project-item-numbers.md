# Per-project item numbers Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Number each project's items from 1, and show only that number outside the db, so `#3` means the third item of its project rather than the third item Swarm ever made.

**Architecture:** Everything stays in the central db. `items` keeps its global `id` as the internal key that every table and foreign key uses. Each item also gets a `number` column, unique within its project. Every place an item leaves the db uses the number instead: the operator's CLI and views, worker inputs and the item numbers workers record, branch names, commit/merge/pull-request text, and module contracts. Item numbers that come back in (CLI references, `items` facts) are resolved within one project.

**Tech Stack:** Python 3.13, SQLite (`sqlite3`), argparse, pytest (`uv run pytest`), pyright.

**Spec:** Agreed with the operator in conversation on 2026-12-14. There is no separate spec document; the decisions are under "Design" below. `GLOSSARY.md` already defines **Item number** (uncommitted in the working tree; Task 1 commits it).

## Design (the agreed decisions)

1. The central db stays the only db. `items.id` remains the internal key; add `items.number`, unique per `(project_id, number)`.
2. An item's number is its project's highest number + 1, assigned in the same transaction as the insert. There is one flat sequence per project starting at 1, shared by every item of any kind or depth (questions and research children included). Numbers are never reused within a project.
3. Outside the db only the number appears: CLI input/output, `swarm status`/`history` (text and JSON), the activity log, branch names, commit/merge/PR text, mirrored issues and cards, module checks, worker run context, worker inputs, and item numbers recorded in facts.
4. The operator names an item `<project>#<number>`. A bare `<number>` or `#<number>` is accepted only when the current directory is the folder of a registered project or is inside it.
5. No upgrade. A db whose `items` table has no `number` column is refused with a message saying to delete it.
6. `swarm new` refuses a project name made only of digits.

## Global Constraints

- Item reference syntax: `<project>#<number>`, e.g. `app#3`; `number` is a positive integer with no sign or spaces. Project names cannot contain `#`, so the first `#` splits the reference.
- The canonical way to print an item for the operator is `item_ref(project, number)` → `"app#3"`. Inside a single project's listing (`swarm status` text, activity log) print `#3` after the project's name, as today.
- JSON and contract keys: `number` replaces `id`, and `parent_number` replaces `parent_id`, wherever an item is described outside the db. `"id"` must not appear as an item key in any status/history JSON, `MirroredItem`, `CheckedItem` or worker input.
- Error copy, verbatim:
  - Old db: `f"{path} was made by an older Swarm, before items were numbered within their project, and cannot be upgraded; delete it to start afresh"`
  - Bare number outside a project folder: `f"name the item as <project>#<number>; {ref!r} only names an item inside a project's folder"`
  - Malformed reference: `f"{ref!r} is not an item; name it as <project>#<number>"`
  - Missing item: `f"no item {item_ref(project, number)}"`
  - Digit-only project name: `"a project name may not be only digits"`
- Internal identifiers that never leave Swarm keep using `id`: run ids, run scratch dirs, working-copy directory names, orchestrator thread names, claims.
- Do not add a migration for existing dbs (Design 5). Remove the existing `wakes` column upgrade in `Db.__init__`: any db that needs it is now refused anyway.

## Review Focus

1. **Two projects created in alternation.** Each project numbers 1, 2, 3… on its own, and `swarm/1` in one repository never depends on the other project. Pinned in Task 1 (`test_each_project_numbers_its_items_from_1`) and Task 4 (`test_branches_and_commits_are_named_by_the_item_number`).
2. **A worker names an item number that differs from its id.** In-flight lists, `items` facts and send-back must all resolve within the item's own project. Pinned in Task 3 by running the whole constraints and decomposition suites with an occupying project (`occupy_first_ids`).
3. **A bare number typed from a subdirectory of a project folder, or from outside every project folder.** The first works; the second gives the "name the item as" error, not another project's item. Pinned in Task 2.
4. **Malformed references** (`app#`, `app#x`, `app#0`, `nope#1`) give a one-line `swarm:` error and exit 1, never a traceback. Pinned in Task 2 (`test_a_malformed_reference_is_refused`).
5. **An old db** gives the old-db message and exit 1, not a traceback from `Swarm()` construction. Pinned in Task 1.

---

### Task 1: Number items within their project in the db

**Files:**
- Modify: `src/swarm/db.py` (SCHEMA `items`, `Db.__init__`, `add_item`, new `item_by_number`)
- Modify: `src/swarm/app.py` (`_create`, `command` return the number)
- Modify: `src/swarm/cli.py` (`main`: build `Swarm()` inside the `try`)
- Modify: `src/swarm/db.py` module docstring, if it needs a line on numbers
- Commit also: `GLOSSARY.md` (already edited)
- Test: `tests/test_item_numbers.py` (new)

**Interfaces:**
- Produces: `items.number INTEGER NOT NULL` with `UNIQUE(project_id, number)`. `Db.add_item(...)` keeps its signature and still returns the internal id.
- Produces: `Db.item_by_number(project_id: int, number: int) -> sqlite3.Row | None`
- Produces: `Swarm.command(...)` for a create command returns `{"created": <number>}`. The CLI prints `Created item {item_ref}` in Task 2; in this task `Created item #<number>` is enough.

- [ ] **Step 1: Write the failing tests** in `tests/test_item_numbers.py`. Give it the same `h` fixture as `tests/test_remove_project.py` (Harness + `h.script.write(LEAF)`), imports `json`, `sqlite3`, `sys`, `pytest`, `from swarm.db import Db`, `from harness import LEAF, Harness`, and `PASS = f'"{sys.executable}" -c "pass"'` as in `tests/test_integrations.py`:

```python
def test_each_project_numbers_its_items_from_1(h):
    h.new("a")
    h.new("b")
    assert h.propose(project="a") == 1
    assert h.propose(project="b") == 1
    assert h.propose(project="a") == 2


def test_children_take_the_next_number_in_their_projects_one_sequence(tmp_path):
    db = Db(tmp_path / "swarm.db")
    a = db.add_project("a", "/a", "/a", "main")
    b = db.add_project("b", "/b", "/b", "main")
    top = db.add_item(a, "x", "s")
    db.add_item(b, "y", "s")
    child = db.add_item(a, "z", "s", parent_id=top, depth=1)
    assert [db.item(i)["number"] for i in (top, child)] == [1, 2]
    assert db.item_by_number(b, 1)["request"] == "y"
    assert db.item_by_number(a, 3) is None


def test_a_db_made_before_item_numbers_is_refused(h):
    db_file = h.home / "data" / "swarm.db"
    db_file.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_file)
    conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, project_id INTEGER)")
    conn.commit()
    conn.close()
    out = h.cli("status", expect=1)
    assert f"{db_file} was made by an older Swarm" in out and "delete it to start afresh" in out
```

- [ ] **Step 2: Run them to see them fail**

Run: `uv run pytest tests/test_item_numbers.py -v`
Expected: the first fails because b's item is #2, the second with `KeyError`/`IndexError: No item with that key` for `number`, and the third with a traceback from `Swarm()` or exit 0.

- [ ] **Step 3: Implement.**
  - In SCHEMA add `number INTEGER NOT NULL` to `items` and `UNIQUE (project_id, number)`.
  - In `Db.__init__`, before `executescript(SCHEMA)`, check whether an `items` table exists without a `number` column (`PRAGMA table_info(items)`). If so, close the connection and raise `SwarmError` with the old-db message. Delete the `wakes` upgrade.
  - In `add_item`, inside the existing `tx()`, insert with `number = (SELECT COALESCE(MAX(number), 0) + 1 FROM items WHERE project_id = ?)`.
  - `Swarm._create` returns the new row's number.
  - In `cli.main`, construct `Swarm()` inside the `try` so a `SwarmError` there prints `swarm: …` and returns 1. Guard `swarm.close()` in `finally` for the case where construction failed.

- [ ] **Step 4: Run the new tests and the whole suite**

Run: `uv run pytest -q`
Expected: all pass. In single-project tests numbers equal ids, so nothing else changes yet.

- [ ] **Step 5: Commit**

```bash
git add GLOSSARY.md src/swarm/db.py src/swarm/app.py src/swarm/cli.py tests/test_item_numbers.py
git commit -m "Number items within their project"
```

---

### Task 2: The operator names items as `<project>#<number>`

**Files:**
- Modify: `src/swarm/items.py` (new `item_ref`)
- Modify: `src/swarm/app.py` (`item_row`, `command`, `_set`, `_move`, `retry`, `set_impact`, `status`, `history`, `new_project`)
- Modify: `src/swarm/cli.py` (item arguments become `str`; all printed item references)
- Modify: `src/swarm/db.py` (`remove_project` claimed list, `_recorded` selects `i.number AS item_number`)
- Modify: `src/swarm/activity.py` (`#{row['item_number']}`)
- Modify: `tests/harness.py`, and every test that passes a bare item number to `h.cli` or reads `["id"]`/`["parent_id"]` from status
- Modify: `README.md` (the command examples at lines ~96–109, 123, 256: `swarm answer app#12 …`, `swarm history app#7`, `swarm/<number>`, `swarm retry <project>#<number>`, plus one sentence on bare numbers inside a project folder)
- Test: `tests/test_item_numbers.py`

**Interfaces:**
- Consumes: `Db.item_by_number` (Task 1).
- Produces: `item_ref(project: str, number: int) -> str` in `src/swarm/items.py`, returning `"app#3"`.
- Produces: `Swarm.item_row(ref: str, cwd: Path | None = None) -> sqlite3.Row`. `cwd` defaults to `Path.cwd()`. It parses `<project>#<n>`, `#<n>` or `<n>`. A bare form resolves to the registered project whose folder is `cwd` or one of `cwd`'s parents (compare resolved paths).
- Produces: `Swarm.retry(ref: str) -> str`, `Swarm.set_impact(ref: str, impact: int) -> str` (both return `item_ref`), `Swarm.history(ref: str)`. `Swarm.command(name, target: str, …)` treats `target` as an item when it contains `#` or is all digits, and otherwise as a project. It returns `created`/`item`/`moved` as `item_ref` strings.
- Produces: status entry keys `number`, `parent_number` (replacing `id`, `parent_id`). History JSON: `{"item": {"project", "number", "title", "request", "state"}, "children": [numbers], "blockers": [numbers], "facts", "findings", "events"}`.
- Produces (harness): `Harness.ref(number: int, project: str = "app") -> str`; `item`, `history`, `path`, `runs`, `answer` take `project: str = "app"` and send `ref(...)`; `item` searches `status(project)` only. Also `Harness.occupy_first_ids(items: int = 2) -> None`: run `swarm new other`, propose `items` items there and `reject` each by `other#n`, so later projects' items have ids unlike their numbers. Tasks 3 and 4 use it.

- [ ] **Step 1: Write the failing tests** in `tests/test_item_numbers.py`:

```python
def test_an_item_is_named_by_its_project_and_number(h):
    h.new("a")
    h.new("b")
    h.propose(project="a")
    h.propose("other", project="b")
    assert h.history(1, project="b")["item"] == {"project": "b", "number": 1, "title": None, "request": "other", "state": "classify"}
    assert "no item a#5" in h.cli("history", "a#5", expect=1)
    assert "no project named 'c'" in h.cli("history", "c#1", expect=1)
    assert "item b#1 is not stalled" in h.cli("retry", "b#1", expect=1)


def test_a_bare_number_names_an_item_of_the_project_whose_folder_you_are_in(h, monkeypatch):
    h.new("a")
    folder = h.new("b")
    h.propose(project="a")
    h.propose("other", project="b")
    (folder / "src").mkdir()
    monkeypatch.chdir(folder / "src")
    for ref in ("1", "#1"):
        assert json.loads(h.cli("history", ref, "--json"))["item"]["request"] == "other"


def test_a_bare_number_outside_every_project_folder_says_how_to_name_the_item(h, monkeypatch):
    h.new("a")
    h.propose(project="a")
    monkeypatch.chdir(h.tmp)
    assert "name the item as <project>#<number>; '1' only names" in h.cli("history", "1", expect=1)


@pytest.mark.parametrize("ref", ["a#", "a#x", "a#0", "a#-1", "#"])
def test_a_malformed_reference_is_refused(h, ref):
    h.new("a")
    assert f"{ref!r} is not an item" in h.cli("history", ref, expect=1)


def test_status_shows_numbers_and_a_reply_names_the_project(h):
    h.new("a")
    h.propose(project="a")
    (item,) = h.items("a")
    assert item["number"] == 1 and "id" not in item and item["parent_number"] is None
    assert "  #1 [classify]" in h.cli("status")
    assert "Created item a#2" in h.cli("propose", "a", "another")


def test_a_project_name_of_only_digits_is_refused(h):
    assert "a project name may not be only digits" in h.cli("new", "42", expect=1)
```

Also add to `tests/test_constraints.py` the reply line's new form: `f"reply with: swarm rework app#{constraint} yes | no"`.

- [ ] **Step 2: Run them to see them fail**

Run: `uv run pytest tests/test_item_numbers.py -v`
Expected: FAIL. `history` has `type=int`, status has `id`, and digit names are accepted.

- [ ] **Step 3: Implement** the Interfaces above. Every operator-facing item mention in `app.py`, `cli.py` and `db.remove_project` uses `item_ref`; the exceptions are the `#n` listing in `_print_status` and the activity log, which already print the project first. `_print_status`'s reply hint becomes `swarm {command} {item_ref} …`. `_move` returns `item_ref`s. Error copy is in Global Constraints.

- [ ] **Step 4: Update the harness and the existing tests.** In `tests/harness.py`, `propose`/`research` parse the number after `#` (unchanged parsing works on `Created item app#3`). Replace each bare `str(item)` passed to `h.cli` (about 29 call sites; `grep -n 'h.cli("[a-z-]*", str(' tests/*.py`) with `h.ref(item)`. Replace status `["id"]`/`["parent_id"]` reads (`grep -n '\["id"\]\|\["parent_id"\]' tests/*.py`) with `["number"]`/`["parent_number"]`.

- [ ] **Step 5: Run the whole suite and pyright**

Run: `uv run pytest -q && uv run pyright`
Expected: all pass, 0 errors.

- [ ] **Step 6: Commit**

```bash
git add src/swarm tests README.md
git commit -m "Name items as <project>#<number>, or by number inside a project's folder"
```

---

### Task 3: Workers see and name item numbers

**Files:**
- Modify: `src/swarm/items.py` (`ItemContext.number`; `input_value` related entries)
- Modify: `src/swarm/facts.py` (`Items.problems`, `Items` docstring/description)
- Modify: `src/swarm/actions.py` (`SendBack.run`)
- Modify: `src/swarm/modules/contracts.py` (`RunContext.item_id` → `item_number`)
- Modify: `src/swarm/workers.py` (`_call` context)
- Modify: `src/swarm/testing/modules/fake-agent/fake_agent.py`, `src/swarm/testing/modules/fake-model/fake_model.py` (script key from `item_number`)
- Modify: `src/swarm_defaults/modules/*` wherever `context["item_id"]` is read (`grep -rn item_id src/swarm_defaults`)
- Test: `tests/test_constraints.py`, `tests/test_decomposition.py`, `tests/test_research.py`, `tests/test_resolution.py` (fixtures)

**Interfaces:**
- Consumes: `Db.item_by_number`, `item_ref`, `Harness.occupy_first_ids`.
- Produces: `ItemContext.number -> int` (property). Related-item input entries are `{"number": <n>, "item": <title or request>, <field>: <value>}`.
- Produces: a fact of type `items` holds item numbers as the worker gave them. Anything that acts on one resolves it with `db.item_by_number(project_id, n)`. `Items.problems` messages: `f"{name}: there is no item {n} in this project"`, `f"{name}: item {n} is part of this item's own work"`.
- Produces: `RunContext = {"skill", "item_number", "project", "state"}`. The test script keys stay `f"{skill}#{n}"` with `n` the item number.
- Produces: `SendBack` reason text `f"sent back by {item_ref(project, number)}"`.

- [ ] **Step 1: Make ids differ from numbers in the suites that exercise this.** In the `h` fixture of `tests/test_constraints.py`, `tests/test_decomposition.py`, `tests/test_research.py` and `tests/test_resolution.py`, call `h.occupy_first_ids()` before the test creates its project. Where a test calls `h.status()` with no project and takes `[0]`, pass `"app"`. Tests that build expected inputs with `f"id: {feature}"` now expect `f"number: {feature}"`.

- [ ] **Step 2: Run them to see them fail**

Run: `uv run pytest tests/test_constraints.py tests/test_decomposition.py tests/test_research.py tests/test_resolution.py -q`
Expected: FAIL. Scripted responses keyed `classify#<number>` aren't found because the context carries the id, inputs show `id:`, and send-back resolves numbers as ids.

- [ ] **Step 3: Implement** the Interfaces above. `in_flight()`, `tree()` and `ancestors()` keep returning internal ids; translate to numbers only where a value is put into inputs or recorded. `Items.problems` resolves each number in the item's project, then compares the resolved id against `tree()` of the top item.

- [ ] **Step 4: Run the whole suite and pyright**

Run: `uv run pytest -q && uv run pyright`
Expected: all pass, 0 errors.

- [ ] **Step 5: Commit**

```bash
git add src/swarm src/swarm_defaults tests
git commit -m "Show workers item numbers and resolve the numbers they name within the project"
```

---

### Task 4: Branches, commit text and module contracts carry the item number

**Files:**
- Modify: `src/swarm/working_copies.py` (`integration`, `leaf` from numbers; commit message)
- Modify: `src/swarm/items.py` (`ItemContext.top_number()`; `Lifecycle._mirror` data)
- Modify: `src/swarm/actions.py` (merge message line 117, PR body line 252)
- Modify: `src/swarm/modules/contracts.py` (`MirroredItem`, `CheckedItem`: `id`→`number`, `parent_id`→`parent_number`)
- Modify: `src/swarm/machine.py` (`ItemView` gains `number: int`, `parent_number: int | None`; `as_data` emits them in place of `id`/`parent_id`)
- Modify: `src/swarm_defaults/modules/github/github_module.py` (lines 117, 150 use `item["number"]`), its tests and fake
- Modify: `tests/test_requirements.py` (the `ItemView(...)` builder), `tests/test_integrations.py` (`issue["number"] == item`)
- Test: `tests/test_item_numbers.py`

**Interfaces:**
- Consumes: `ItemContext.number` (Task 3), `Harness.occupy_first_ids` (Task 2).
- Produces: `integration_branch(top_number: int) -> str` → `"swarm/<top_number>"`; `leaf_branch(top_number: int, number: int) -> str` → `"swarm/<top_number>-<number>"`; `ItemContext.top_number() -> int`.
- Produces: commit message `f"{label}\n\nSwarm item {number}, {skill_name}"`, merge message `f"Merge item {number}: {label}"`, PR body line `f"Swarm item {number}."`.
- Produces: `MirroredItem` and `CheckedItem` keys `number` and `parent_number`, with no `id` key.

- [ ] **Step 1: Write the failing tests** in `tests/test_item_numbers.py`:

```python
def test_branches_and_commits_are_named_by_the_item_number(h):
    h.occupy_first_ids()
    h.new()
    item = h.propose()
    h.run()
    assert item == 1 and h.item(item)["state"] == "merge"
    log = h.git("log", "--format=%B", "swarm/1")
    assert "Swarm item 1, code" in log and "Merge item 1:" in log


def test_a_mirrored_item_carries_its_number(h):
    h.occupy_first_ids()
    h.write_central(modules={"issue_tracking": {"module": "fake-mirror"}})
    h.new(verification=PASS)
    item = h.propose()
    issue = json.loads(h.mirror_state.read_text())["issues"]["issues-1"]["item"]
    assert item == 1 and issue["number"] == 1 and issue["parent_number"] is None and "id" not in issue
```

Add `h.occupy_first_ids()` to the `h` fixture of `tests/test_implementation.py`. Its `operator_merges(f"swarm/{item}")` calls then prove the integration branch is named by number.

- [ ] **Step 2: Run them to see them fail**

Run: `uv run pytest tests/test_item_numbers.py tests/test_implementation.py -q`
Expected: FAIL. The branch is `swarm/3`, not `swarm/1`, and the mirrored item has `id`.

- [ ] **Step 3: Implement** the Interfaces above. Working-copy directory names (`scratch_path`) keep the internal id.

- [ ] **Step 4: Run the whole suite, the module contract suites and pyright**

Run: `uv run pytest -q && uv run pyright`
Expected: all pass (including `src/swarm_defaults/modules/github/tests`), 0 errors.

- [ ] **Step 5: Commit**

```bash
git add src/swarm src/swarm_defaults tests
git commit -m "Name branches, commits and mirrored items by the item number"
```
