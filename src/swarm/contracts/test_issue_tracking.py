"""Contract suite for the Issue Tracking module type. contract.py arranges "default"."""

from __future__ import annotations

from swarm.testing.requests import mirrored_item

MODULE_TYPE = "issue_tracking"

ITEM = mirrored_item()


def test_an_item_becomes_an_issue_and_later_updates_the_same_issue(subject, tmp_path):
    tracker = subject.make("default")
    first = tracker.mirror_issue(str(tmp_path), ITEM, None)
    assert isinstance(first["external_id"], str) and first["external_id"]
    again = tracker.mirror_issue(str(tmp_path), {**ITEM, "state": "research"}, first["external_id"])
    assert again["external_id"] == first["external_id"]
