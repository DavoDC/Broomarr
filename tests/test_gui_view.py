"""Pure view helpers (gui/view.py): no NiceGUI, no network."""
from gui import view


def test_hold_label_shows_count_only_when_nonzero():
    assert view.hold_label("Hold Queue", 0) == "Hold Queue"
    assert view.hold_label("Hold Queue", 3) == "Hold Queue (3)"


def test_pending_count_counts_only_pending():
    items = {"1": {"state": "PENDING"}, "2": {"state": "CANCELLED"},
             "3": {"state": "REMOVED"}, "4": {"state": "PENDING"}}
    assert view.pending_count(items) == 2
