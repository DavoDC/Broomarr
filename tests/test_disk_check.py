"""After a removal: did the files leave the disk? Fake services only."""

import json
import urllib.parse

import pytest

import reclaim
from gui import view
from test_reclaim import (CONFIG, NOW, build_fetch, episode, history_row,
                          make_evidence, make_queue, make_request, series_row)

import broomarr

FOLDER = "/tv/A Show"


def _run(tmp_path, recycle_bin="", stays=False, listable=True, config_ok=True):
    """One removal against a fake Sonarr. Returns (result, record, history)."""
    removed = set()
    series = dict(series_row(id=1), path=FOLDER)
    base = build_fetch([series], {1: [episode(1, 1)]}, [history_row()],
                       removed_ids=removed)

    def fetch(url, headers=None):
        if url.endswith("/api/v3/config/mediamanagement"):
            if not config_ok:
                raise OSError("no answer")
            return {"recycleBin": recycle_bin}
        if "/api/v3/filesystem?" in url:
            query = urllib.parse.parse_qs(url.split("?", 1)[1])
            assert query["path"] == ["/tv/"]
            there = listable and (stays or 1 not in removed)
            return {"directories": [{"path": FOLDER + "/"}] if there else []}
        return base(url, headers)

    lib = broomarr.Library(CONFIG, fetch=fetch, now=NOW)
    queue = make_queue(tmp_path, NOW)
    item_id = queue.flag("tv", 1, "A Show", 1000, make_evidence())
    result = reclaim.execute(lib, None, queue, [item_id], CONFIG,
                             request=make_request(removed), sleep=lambda s: None)
    history = json.loads((tmp_path / "reclaim-history.json").read_text())
    return result["disk"][item_id], queue.items[item_id], history[-1]


@pytest.mark.parametrize("kwargs,expected", [
    ({}, "freed"),
    ({"stays": True}, "left"),
    ({"recycle_bin": "/bin"}, "recycled"),
    ({"recycle_bin": "/bin", "stays": True}, "left"),
    ({"listable": False}, "unknown"),
    ({"config_ok": False}, "unknown"),
    ({"config_ok": False, "stays": True}, "left"),
])
def test_disk_outcome_is_returned_and_recorded(tmp_path, kwargs, expected):
    outcome, record, logged = _run(tmp_path, **kwargs)
    assert outcome == expected
    assert record["state"] == "REMOVED"
    assert record["disk"] == logged["disk"] == expected


@pytest.mark.parametrize("disk,word", [
    ("freed", "Gone from disk"),
    ("recycled", "recycle bin"),
    ("left", "Still on disk"),
    ("unknown", "Not confirmed"),
    (None, "Not checked"),
])
def test_history_popup_says_what_happened_to_the_files(disk, word):
    record = {"kind": "tv", "size_bytes": 1000, "evidence": {}}
    if disk:
        record["disk"] = disk
    facts = dict(view.history_detail(record)[0])
    assert word in facts["Files"]


@pytest.mark.parametrize("disk,badge", [
    ("freed", "REMOVED"), (None, "REMOVED"), ("unknown", "UNCONFIRMED"),
    ("recycled", "IN BIN"), ("left", "ON DISK"),
])
def test_history_badge_does_not_claim_more_than_was_checked(disk, badge):
    assert view.removed_badge({"disk": disk} if disk else {}) == badge


@pytest.mark.parametrize("outcomes,tone", [
    (["freed", "freed"], "positive"), (["freed", "unknown"], "warning"),
    (["unknown", "recycled"], "warning"), (["recycled", "left"], "negative"),
])
def test_removal_toast_takes_the_worst_outcome(outcomes, tone):
    disk = {str(i): outcome for i, outcome in enumerate(outcomes)}
    text, kind = view.removal_message({"removed": list(disk), "disk": disk})
    assert kind == tone
    assert text.startswith("Removed 2 item(s).")
