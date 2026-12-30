"""History shows what happened in Seerr: a popup row beside Files."""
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
