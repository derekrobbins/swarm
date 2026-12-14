"""Contract suite for the Project Management module type. contract.py arranges "default"."""

from __future__ import annotations

MODULE_TYPE = "project_management"

ITEM = {"id": 1, "project": "contract", "title": "A title", "request": "Do a thing", "kind": "feature",
        "impact": 3, "state": "classify", "stalled": False, "stalled_reason": None, "parent_id": None, "finished": False}
COLUMNS = ["classify", "research", "done"]


def test_an_item_is_placed_on_the_board_and_moved_between_columns(subject, tmp_path):
    board = subject.make("default")
    first = board.mirror_card(str(tmp_path), ITEM, COLUMNS, None)
    assert isinstance(first["external_id"], str) and first["external_id"]
    again = board.mirror_card(str(tmp_path), {**ITEM, "state": "research"}, COLUMNS, first["external_id"])
    assert again["external_id"] == first["external_id"]
