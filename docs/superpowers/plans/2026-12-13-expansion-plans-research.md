# Expansion Plans Research Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Expansion runs right after classification, plans research as research requests, and each request becomes its own research item from the codebase or the web; the item is expanded again after each research round, up to 5 rounds.

**Architecture:** Core gains only generic pieces: two fact types (`one_of`, `pieces`), three optional fact-table fields (`values`, `carries`, `mark`), two requirements (`visits_below`, `fact_is`), one action (`note`), per-piece facts in `create_children`, and a `depth_limited` switch on `creates`. Everything about research lives in `src/swarm_defaults/config.yaml` and the default skills (ADR 0009). Expansion writes `research_requests` (a `pieces` fact); the `researching` state turns them into children through the `research` children fact, then waits for them.

**Tech Stack:** Python 3, pydantic, SQLite, pytest, YAML configuration.

**Spec:** `docs/adr/0011-expansion-plans-research-as-child-items.md` and GitHub issue #5 (state table, stories 22, 26, 26a, 62, the limits paragraph). Read both. `GLOSSARY.md` has the terms: research request, research round, unresearched.

## Global Constraints

- Research round limit: 5 per item. Decomposition depth limit default: 5 (was 3). `expand.visit_limit`: 10. Other states keep the global `visit_limit` of 6.
- Research items do not count toward the depth limit.
- Nothing in `src/swarm/` may name a default state, skill or fact (`research`, `expand`, `source`, `unresearched` …). Core changes must be generic (ADR 0009, memory note "open, configurable state machine").
- `expand` runs on `model` with no tools. `research-code` has tools `[read_files]` only. `research-web` has tools `[search_web]` only (which brings `fetch_page`).
- Findings are written only by research items. The parent item never writes `findings`.
- The `unknowns` fact and the `research` state and skill are removed. No migration: an item resting in a removed state is already stalled by `orchestrator.py:144-146` with "its state 'research' is no longer in the configuration".
- Run tests with `uv run pytest`. The whole suite must pass at the end of every task.

## Review Focus

1. **A research item that stalls** leaves its parent waiting in `researching` forever. Expected: the stall is visible on the research item in `swarm status`, and the parent shows as resting in `researching`, not stalled. Test: Task 5, `test_a_stalled_research_item_holds_its_parent_in_researching`.
2. **Expansion that keeps requesting the same research** must stop at the round limit and go on, not stall. Test: Task 5, `test_at_the_round_limit_the_item_goes_on_with_its_requests_recorded_as_unresearched`.
3. **At the limit with no description at all** (nothing could be established). Expected: the item stalls at `expand` with the normal "no state it may enter" reason, since `grill-arch` needs a description. Test: Task 5, `test_at_the_round_limit_with_no_description_the_item_stalls_at_expand`.
4. **A research item that raises a question** waits for the answer, then is researched again. The parent keeps waiting. Test: Task 5, `test_a_research_item_can_raise_a_question_and_its_parent_waits_for_it`.
5. **A decomposed child at the depth limit** must still be able to make research items. Test: Task 2, `test_children_of_a_fact_that_is_not_depth_limited_ignore_the_depth_limit`.

---

### Task 1: Fact types `one_of` and `pieces`, and the `mark` field

**Files:**
- Modify: `src/swarm/facts.py` (`FactDef`, new types, `TYPES`, `check_fact`)
- Modify: `src/swarm/app.py:221-250` (`status`: add `marks`)
- Modify: `src/swarm/cli.py:69-95` (`_print_status`: print marks)
- Test: `tests/test_fact_types.py`, `tests/test_activity.py` or a new `tests/test_status_marks.py`

**Interfaces:**
- Produces:
  - `FactDef.values: list[str] | None = None`. Used by `one_of` only.
  - `FactDef.carries: list[str] = []`. Used by `pieces` only: the names of the facts each piece carries.
  - `FactDef.mark: str | None = None`. Any type. A word shown in `swarm status` while the fact is not empty.
  - Type `one_of`. Shape `Literal[tuple(values)]`. `check` refuses a missing or empty `values`. Every other type refuses `values`, with the same message style as `choices`/`creates` in `check_fact`.
  - Type `pieces`. Shape `list[<model with title: str (min 1), description: str (min 1), and one field per carried fact, shaped by that fact's type>]`, with `extra="forbid"`. Recorded as plain data: `[{"title": ..., "description": ..., "<carried>": ...}]`. `check` refuses carried facts that are not in the table, or whose type creates items or is itself `pieces`. Every other type refuses `carries`.
  - Status entries gain `"marks": list[str]`: the `mark` of every fact on the item that is not empty. The CLI prints each one next to `claimed`/`STALLED`.

- [ ] **Step 1: Write the failing tests** in `tests/test_fact_types.py`, adding these to `FACTS`: `"source": {"type": "one_of", "values": ["codebase", "web"]}` and `"requests": {"type": "pieces", "carries": ["source"]}`.

```python
def test_a_one_of_fact_accepts_only_its_values(bench):
    item = bench.create()
    assert record(bench, item, {"source": "web"}) is None
    assert bench.db.facts(item)["source"] == "web"
    with pytest.raises(ValidationError):
        record(bench, item, {"source": "memory"})

def test_pieces_are_recorded_as_plain_data_with_the_facts_they_carry(bench):
    item = bench.create()
    record(bench, item, {"requests": [{"title": "t", "description": "d", "source": "codebase"}]})
    assert bench.db.facts(item)["requests"] == [{"title": "t", "description": "d", "source": "codebase"}]
    with pytest.raises(ValidationError):
        record(bench, item, {"requests": [{"title": "t", "description": "d", "source": "memory"}]})
```

Add these cases to the parametrised `test_an_entry_in_the_facts_table_that_its_type_cannot_honour_is_refused`:
- `{"type": "one_of"}`, refused for having no values;
- `{"type": "text", "values": ["a"]}`, refused because `values` is only for `one_of`;
- `{"type": "pieces", "carries": ["nope"]}`, refused because the carried fact is not in the table;
- `{"type": "pieces", "carries": ["questions"]}`, refused because a carried fact may not create items;
- `{"type": "text", "carries": ["notes"]}`, refused because `carries` is only for `pieces`.

Status test, through `Harness` with a project config that adds a fact `flag: {type: text, mark: "flagged"}` and a state whose step does `set_facts: {flag: "x"}`:

```python
assert h.item(item)["marks"] == ["flagged"]
assert "flagged" in h.cli("status")
```

- [ ] **Step 2: Run the tests and see them fail.** `uv run pytest tests/test_fact_types.py -q`. Expected: KeyError / ConfigError on `one_of`.
- [ ] **Step 3: Implement.** Build the `pieces` piece model with `pydantic.create_model`, the same way `build_schema` does.
- [ ] **Step 4: Run the whole suite and see it pass.** `uv run pytest -q`
- [ ] **Step 5: Commit.** `git commit -m "Add one_of and pieces fact types, and a status mark on facts"`

---

### Task 2: Children carry facts, and the depth limit can be switched off per children fact

**Files:**
- Modify: `src/swarm/facts.py` (`Piece`, `Creates`, `Children.create`)
- Modify: `src/swarm/actions.py:208-225` (`CreateChildren`)
- Modify: `src/swarm/config.py:87` (`depth_limit` default 5), `src/swarm_defaults/config.yaml:51` (`depth_limit: 5`)
- Test: `tests/test_fact_types.py`

**Interfaces:**
- Consumes: the `pieces` type from Task 1.
- Produces:
  - `Piece.facts: dict[str, Any] = field(default_factory=dict)`. `Children.create` sets each one on the child with `db.set_fact`.
  - `Creates.depth_limited: bool = True`. When it is false, `Children.create` skips the depth-limit check.
  - `create_children` action: `from` may name a `text_list` fact (as now) or a `pieces` fact. For pieces, each child gets `Piece(title, description, facts={carried: value})`.

- [ ] **Step 1: Write the failing tests.**

```python
def test_children_carry_the_facts_their_piece_names(bench):
    item = bench.create()
    recording = Recording(ItemContext(bench.db, bench.project, item), bench.items)
    create_children(recording, "children", [Piece("Tetris", "what Tetris is", facts={"source": "web"})])
    (child,) = bench.db.children(item)
    assert (child["title"], child["request"]) == ("Tetris", "what Tetris is")
    assert bench.db.facts(child["id"])["source"] == "web"

def test_children_of_a_fact_that_is_not_depth_limited_ignore_the_depth_limit(tmp_path):
    bench = Bench(tmp_path, {**machine(research={"type": "children", "creates": {"state": "start", "depth_limited": False}}),
                             "limits": {"depth_limit": 0}})
    item = bench.create()
    recording = Recording(ItemContext(bench.db, bench.project, item), bench.items)
    create_children(recording, "research", [Piece("a", "do a")])
    assert len(bench.db.children(item)) == 1

def test_the_default_depth_limit_is_five():
    assert Limits().depth_limit == 5
```

Also test that `CreateChildren.validate` accepts `from` naming a `pieces` fact and still refuses a `text` fact. Then test, through a bench state with steps `[{action: create_children, with: {from: requests, via: children}}]`, that a recorded `requests` piece becomes a child with its title, request and `source` fact.

- [ ] **Step 2: Run the tests and see them fail.**
- [ ] **Step 3: Implement.** `_typed_fact` in `actions.py` takes one type name. Widen it to accept a tuple, or check `in ("text_list", "pieces")` inline.
- [ ] **Step 4: Run the whole suite and see it pass.** `uv run pytest -q`. `test_decomposition_beyond_the_depth_limit_stalls` must still pass: it sets its own limit, so check that it does not rely on the old default of 3. If it does, give it an explicit `limits.depth_limit`.
- [ ] **Step 5: Commit.** `git commit -m "Let created children carry facts and opt out of the depth limit"`

---

### Task 3: The requirements `visits_below` and `fact_is`, and the `note` action

**Files:**
- Modify: `src/swarm/machine.py` (`ItemView.visits`, `_WITH_ARG`, `_validate_entry`)
- Modify: `src/swarm/items.py:86-99` (`view()` fills `visits`)
- Modify: `src/swarm/db.py` (new `visit_counts`)
- Modify: `src/swarm/actions.py` (`Note`, `REGISTRY`), `src/swarm/config.py` (`ACTIONS` gets `"note"`)
- Modify: `src/swarm/modules/contracts.py` (`CheckedItem` gets `visits` if `as_data` passes it to module checks)
- Test: new `tests/test_requirements.py`, plus `tests/test_fact_types.py` or `tests/test_item_lifecycle.py` for `note`

**Interfaces:**
- Produces:
  - `Db.visit_counts(item_id: int) -> dict[str, int]`: entries per state since `visit_epoch`. It uses the same query as `Db.visits`, grouped by `to_state`.
  - `ItemView.visits: dict[str, int] = field(default_factory=dict)`.
  - `{visits_below: {state: <name>, count: <n>}}`: passes when `visits.get(state, 0) < count`. Validation refuses any other shape and refuses a non-integer `count`.
  - `{fact_is: [<fact path>, <value>]}`: passes when `i.fact(path) == value`. Validation requires a list of two.
  - `note` action: `with: {text: "<words>"}`. It adds an event of kind `note` with that text and returns `CONTINUE`. Validation requires exactly `text`, as a non-empty string.

- [ ] **Step 1: Write the failing tests** in `tests/test_requirements.py`, using `machine.passes` on hand-built `ItemView`s:

```python
def view(**kw): return ItemView(id=1, kind="feature", state="s", impact=3, parent_id=None, origin=None, depth=0, **kw)

def test_visits_below_counts_entries_into_the_named_state():
    rule = [{"visits_below": {"state": "researching", "count": 5}}]
    assert passes(rule, view(visits={"researching": 4}))
    assert not passes(rule, view(visits={"researching": 5}))
    assert passes(rule, view())

def test_fact_is_compares_a_fact_with_a_value():
    assert passes([{"fact_is": ["source", "web"]}], view(facts={"source": "web"}))
    assert not passes([{"fact_is": ["source", "web"]}], view(facts={"source": "codebase"}))
    assert not passes([{"fact_is": ["source", "web"]}], view())

@pytest.mark.parametrize("entry", [{"visits_below": "researching"}, {"visits_below": {"state": "x"}},
                                   {"visits_below": {"state": "x", "count": "5"}}, {"fact_is": "source"}])
def test_malformed_arguments_are_refused(entry):
    with pytest.raises(ConfigError):
        validate_requirements([entry], "test")
```

Lifecycle test: an item that has entered a state twice has `view().visits == {"<state>": 2}`. Note test: a bench state with steps `[{action: note, with: {text: "limit reached"}}]` puts an event `("note", "limit reached")` in `db.history`, and a config with `note` and no `text` is refused.

- [ ] **Step 2: Run the tests and see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the whole suite and see it pass.** `uv run pytest -q`
- [ ] **Step 5: Commit.** `git commit -m "Add visits_below and fact_is requirements and a note action"`

---

### Task 4: The default machine: expansion plans research

**Files:**
- Modify: `src/swarm_defaults/config.yaml` (facts, commands, states: see below)
- Create: `src/swarm_defaults/skills/research-code.md`, `src/swarm_defaults/skills/research-web.md`
- Modify: `src/swarm_defaults/skills/expand.md`
- Delete: `src/swarm_defaults/skills/research.md`
- Modify: `tests/harness.py:28-38` (`LEAF`)
- Modify: every test that asserts a path through `research`, or writes `unknowns`: `tests/test_default_flow.py:39,65,81,85-90`, `tests/test_constraints.py:83`, `tests/test_resolution.py:39`, `tests/test_orchestrator.py:32,53,142`, `tests/test_implementation.py:70,123,142,183-190,202`
- Rewrite: `tests/test_research.py`

**Interfaces:**
- Consumes: everything from Tasks 1–3.
- Produces (configuration):
  - Facts:
    - remove `unknowns`;
    - add `source: {type: one_of, values: [codebase, web], description: "Where the research must look: this repository, or the web."}`;
    - add `research_requests: {type: pieces, carries: [source], description: "Each thing still to be established before the item can be described from evidence alone: what, why, and where to look. Empty if nothing is missing."}`;
    - add `unresearched: {type: pieces, carries: [source], mark: research limited, description: "Research requested but not carried out, because the item reached its research round limit."}`;
    - add `research: {type: children, description: "The item's research items.", creates: {state: queued, kind: research_question, depth_limited: false}}`.
    - `description`'s text adds: "Built only from the request, findings and settled answers; empty if nothing can be described from them yet."
  - Commands: `research.create.state: expand`.
  - States:
    - `classify.next: [expand]`.
    - `expand`:
      - steps: the skill `expand`, reading `[request, kind, research.request, research.findings, ancestors.research.findings, questions.answer, parent.description, ancestors.spec]` and writing `[description, research_requests]`;
      - then `set_facts {unresearched: null}`, requires `[&rounds_left {visits_below: {state: researching, count: 5}}]`;
      - then `set_facts {unresearched: {fact: research_requests}}`, requires `[{fact_not_empty: research_requests}, {not: *rounds_left}]`;
      - then `note {text: "Research round limit reached (5); the outstanding research requests are recorded as unresearched."}`, with the same requirements;
      - `visit_limit: 10`;
      - `next: [researching, done, conflicts, grill-arch]`;
      - `requires`: `has_kind`, `{kind_not: question}`, `{no_fact: source}`, `{not: {fact_true: rejected}}`, `{children_in: {via: research, states: [done, rejected]}}`, the existing `blockers_in` lines, and `*answered`.
    - `researching` (new):
      - steps: `create_children {from: research_requests, via: research}`, requires `[{fact_not_empty: research_requests}]`; then `set_facts {research_requests: null}`; then `wait`;
      - `next: [expand]`;
      - `requires: [{fact_not_empty: research_requests}, *rounds_left, {kind_not: question}, {not: {fact_true: rejected}}]`.
    - `queued.next: [research-code, research-web, expand]`.
    - `research-code` / `research-web` (new):
      - skill `research-code` / `research-web`, reading `[request, questions.answer, parent.request, parent.description]` and writing `[findings, questions]`;
      - `next: [questions, done]`;
      - requires `[{fact_is: [source, codebase]}]` / `[{fact_is: [source, web]}]`, `{not: {fact_true: rejected}}`, `*answered`.
    - Remove the `research` state. Define the `&answered` anchor at its first use, now in `expand`.
    - `conflicts.requires` and `grill-arch.requires`: drop `{fact_empty: unknowns}`.
    - `conflicts.reads`, `grill-arch.reads`, `grill.reads`, `spec.reads`: replace `findings` with `research.findings`, and add `unresearched` to `grill-arch`, `grill` and `spec`.
    - `done`'s first group becomes `[{kind_is: research_question}, {any: [[{completed: expand}], [{completed: research-code}], [{completed: research-web}]]}, *answered]`.
  - Skills:
    - `expand.md`: `runs_on: model`, no `tools`, no `working_copy`. The text says:
      - build the description only from the request, findings and answers;
      - make a research request for every concept or fact the description would need that is not established yet, including well-known things ("a Tetris clone" means a request for what Tetris is: rules, pieces, scoring, controls);
      - for anything about this repository, request `source: codebase`;
      - do not request again what `research.request` shows was already researched, unless the findings show a different question is needed;
      - leave `research_requests` empty only when the description rests entirely on evidence.
    - `research-code.md`: today's `research.md` cut down to the repository: `tools: [read_files]`, `working_copy: base`, `time_limit: 1200`, cites `path:lines`.
    - `research-web.md`: today's `research.md` cut down to the web: `tools: [search_web]`, `working_copy: base`, `time_limit: 1200`, fetches each page with `fetch_page` and cites its URL.
  - `LEAF`: drop `"research"`. `"expand"` becomes `[{"result": {"description": "Write hello.txt.", "research_requests": []}}]`.

- [ ] **Step 1: Update `LEAF` and the path assertions** listed under Files to the new flow (`["classify", "expand", "grill-arch", …]`). Change `test_a_proposed_research_question_leaves_at_research` to `test_a_proposed_research_question_is_done_after_expansion`, with path `["classify", "expand", "done"]`. In `test_implementation.py:70`, move `"expand"` out of the read-only list and assert `tools["expand"] is None`. Change `test_an_item_with_no_state_it_may_enter_stalls` to override `expand.next: [grill-arch]` and script `{"description": "", "research_requests": []}`, so the expected reason stays "no state it may enter after 'expand'; requirements failed for grill-arch". In `test_orchestrator.py`, replace the `"research"` first-run markers with `"expand"`.
- [ ] **Step 2: Rewrite `tests/test_research.py`** (keep the `h` fixture, `PAGE` and `_finding`):

```python
def test_expansion_requests_research_and_each_request_becomes_a_research_item(h):
    h.script.write({**LEAF,
        "expand": [{"result": {"description": "", "research_requests": [
                        {"title": "What widgets are", "description": "Their colour, from the docs", "source": "web"},
                        {"title": "Existing notes", "description": "What notes.txt says", "source": "codebase"}]}},
                   {"result": {"description": "Write hello.txt.", "research_requests": []}}],
        "research-web": [{"tool_calls": [{"name": "fetch_page", "args": {"url": PAGE}}],
                          "result": {"questions": [], "findings": [_finding("widgets are blue", PAGE, "Widgets are blue")]}}],
        "research-code": [{"result": {"questions": [], "findings": [_finding("the answer", "notes.txt:2", "the answer is 42")]}}]})
    item = h.propose()
    h.run()
    assert h.path(item)[:5] == ["classify", "expand", "researching", "expand", "grill-arch"]
    web, code = [i for i in h.items() if i["parent_id"] == item]
    assert (web["kind"], web["title"]) == ("research_question", "What widgets are")
    assert h.path(web["id"]) == ["queued", "research-web", "done"]
    assert h.path(code["id"]) == ["queued", "research-code", "done"]
    second = h.runs(item, "expand")[1]["inputs"]
    assert "widgets are blue" in second and "the answer" in second

def test_research_workers_get_only_their_own_sources_tools(h): ...
    # research-code: call["tools"] == ["read_files"], no bridged tools
    # research-web: not call["tools"] (empty or None), bridged names == ["search_web", "fetch_page"]
    # expand: call.get("tools") is None (a model call)

def test_only_checked_findings_are_kept_on_a_research_item(h): ...
    # the old seven-finding table and reasons, now scripted for research-web/research-code on one research item each

def test_a_research_question_plans_its_own_research_and_is_done_when_expansion_needs_no_more(h):
    # h.research("What colour are widgets?"): path == ["expand", "researching", "expand", "done"]

def test_a_decomposed_child_is_shown_its_ancestors_findings(h): ...
    # parent researched once, then spec says small_enough False and decompose gives one child;
    # the child's first expand inputs contain the parent's research finding claim
```

- [ ] **Step 3: Run the tests and see them fail.** `uv run pytest -q`
- [ ] **Step 4: Change `config.yaml` and the skills** as listed above.
- [ ] **Step 5: Run the whole suite and see it pass.** `uv run pytest -q`. Also run `uv run swarm module-test`, if the defaults have a check that loads `config.yaml` (`tests/test_defaults.py`).
- [ ] **Step 6: Commit.** `git commit -m "Expansion plans research; each research request becomes its own research item (ADR 0011)"`

---

### Task 5: Research rounds: the limit, questions, and stalls

**Files:**
- Test: `tests/test_research.py`
- Modify: `src/swarm_defaults/config.yaml` only if a test shows the Task 4 configuration is wrong

**Interfaces:**
- Consumes: the default machine from Task 4.

- [ ] **Step 1: Write the tests.**

```python
def test_at_the_round_limit_the_item_goes_on_with_its_requests_recorded_as_unresearched(h):
    ask = {"result": {"description": "Write hello.txt.", "research_requests": [
        {"title": "More", "description": "more about widgets", "source": "web"}]}}
    h.script.write({**LEAF, "expand": [ask] * 6,
                    "research-web": [{"result": {"questions": [], "findings": []}}] * 5})
    item = h.propose()
    h.run()
    path = h.path(item)
    assert path.count("researching") == 5 and path[path.index("grill-arch") - 1] == "expand"
    assert h.history(item)["facts"]["unresearched"] == [{"title": "More", "description": "more about widgets", "source": "web"}]
    assert any(e.get("kind") == "note" and "limit" in e["detail"] for e in h.history(item)["events"])  # match db.history's event shape
    assert "research limited" in h.item(item)["marks"]
    assert "unresearched" in h.runs(item, "grill-arch")[0]["inputs"]

def test_at_the_round_limit_with_no_description_the_item_stalls_at_expand(h):
    # as above but every expand result has description ""; status: stalled, state "expand", reason mentions grill-arch

def test_a_research_item_can_raise_a_question_and_its_parent_waits_for_it(h):
    # research-code raises a consequential question; after h.run(): parent state "researching", research item in "questions",
    # question in "ask-operator"; h.answer(q, option=1); h.run(): research item path ends ["questions", "research-code", "done"],
    # parent path continues "expand", "grill-arch"

def test_a_stalled_research_item_holds_its_parent_in_researching(h):
    # research-web: [{"error": "boom"}] * 2  (worker_retries is 1 in Harness): research item stalled; parent state "researching", not stalled

def test_unresearched_is_cleared_when_a_later_expansion_is_within_the_limit(h):
    # Take an item through the limit (as in the first test), then send it back with a constraint, the way
    # tests/test_constraints.py does, which clears its visit counts. Script its next expand with research_requests [].
    # Expected: history facts have no "unresearched", and "research limited" is not in its marks.
```

- [ ] **Step 2: Run the tests.** `uv run pytest tests/test_research.py -q`. Expected: these pass against Task 4's configuration. Where one fails, fix `config.yaml`, not the test, unless the test contradicts ADR 0011.
- [ ] **Step 3: Run the whole suite and see it pass.** `uv run pytest -q`
- [ ] **Step 4: Commit.** `git commit -m "Test research rounds: the limit, questions raised during research, and stalls"`

---

### Task 6: Docs that describe the old flow

**Files:**
- Modify: `README.md` (any description of the research → expand order or the `research` state)
- Modify: `src/swarm_defaults/config.yaml` header comments if they mention research before expansion

- [ ] **Step 1: Find mentions of the old flow.** `grep -n -i "research" README.md src/swarm_defaults/config.yaml` and fix each one that describes the old order.
- [ ] **Step 2: Run the whole suite.** `uv run pytest -q`
- [ ] **Step 3: Commit.** `git commit -m "Describe the research rounds in the README"`
