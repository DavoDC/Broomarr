"""Pure view helpers (gui/view.py): no NiceGUI, no network."""
from gui import view


def test_hold_label_shows_count_only_when_nonzero():
    assert view.hold_label("Hold Queue", 0) == "Hold Queue"
    assert view.hold_label("Hold Queue", 3) == "Hold Queue (3)"


def test_pending_count_counts_only_pending():
    items = {"1": {"state": "PENDING"}, "2": {"state": "CANCELLED"},
             "3": {"state": "REMOVED"}, "4": {"state": "PENDING"}}
    assert view.pending_count(items) == 2


def test_confirm_matches_only_on_exact_remove():
    assert view.confirm_matches("REMOVE")
    assert view.confirm_matches("  REMOVE ")
    for typed in ("", None, "remove", "Remove", "REMOV", "REMOVED", "RE MOVE"):
        assert not view.confirm_matches(typed)


def test_remove_button_props_are_grey_until_confirmed():
    off = view.remove_button_props(False)
    on = view.remove_button_props(True)
    assert "color=red" not in off and "disable" in off
    assert "color=red" in on and "disable" not in on.split()
