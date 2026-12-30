"""History shows what happened in Seerr: a popup row beside Files, and a card badge."""
import pytest

from gui import view


@pytest.mark.parametrize("outcome,words", [
    ("cleared", "Cleared"),
    ("absent", "Not tracked there"),
    ("failed", "Not cleared, clear it by hand"),
])
def test_history_popup_has_a_seerr_row_beside_files(outcome, words):
    facts = view.history_detail({"kind": "tv", "disk": "freed", "seerr": outcome, "evidence": {}})[0]
    labels = [label for label, _ in facts]
    assert labels[labels.index("Files") + 1] == "Seerr"
    assert dict(facts)["Seerr"] == words


def test_history_popup_has_no_seerr_row_when_the_field_is_missing():
    facts = view.history_detail({"kind": "tv", "disk": "freed", "evidence": {}})[0]
    assert "Seerr" not in dict(facts)


@pytest.mark.parametrize("outcome,badge", [
    ("cleared", "SEERR CLEARED"), ("absent", "NOT IN SEERR"), ("failed", "SEERR BY HAND"),
])
def test_history_card_shows_the_seerr_status_too(outcome, badge):
    assert view.seerr_badge({"seerr": outcome}) == badge


def test_history_card_has_no_seerr_badge_when_the_field_is_missing():
    assert view.seerr_badge({"disk": "freed"}) is None
