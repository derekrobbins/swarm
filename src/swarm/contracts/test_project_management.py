"""Contract suite for the Project Management module type. contract.py arranges "default"."""

from __future__ import annotations

from swarm.testing.requests import mirrored_item

MODULE_TYPE = "project_management"

ITEM = mirrored_item()
COLUMNS = ["classify", "research", "done"]


def test_an_item_is_placed_on_the_board_and_moved_between_columns(subject, tmp_path):
    board = subject.make("default")
    first = board.mirror_card(str(tmp_path), ITEM, COLUMNS, None)
    assert isinstance(first["external_id"], str) and first["external_id"]
    again = board.mirror_card(str(tmp_path), {**ITEM, "state": "research"}, COLUMNS, first["external_id"])
    assert again["external_id"] == first["external_id"]
