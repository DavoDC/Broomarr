"""GUI-34: the flag-time reasons follow an item into the Hold Queue and
History rows."""
import pytest

pytest.importorskip("nicegui")

from gui import view  # noqa: E402
from gui_server import demo_server, get  # noqa: E402


def test_safe_snapshot_reads_all_conditions_hold():
    assert view.evidence_verdict({"safe": True, "reasons": []}) == [
        "All conditions hold."]


def test_reasons_are_listed_one_per_line():
    lines = view.evidence_verdict({"safe": False, "reasons": ["a", "b"]})
    assert lines == ["- a", "- b"]


@pytest.mark.parametrize("evidence", [None, {}, {"safe": True},
                                      {"reasons": []}])
def test_a_missing_snapshot_is_never_read_as_safe(evidence):
    lines = view.evidence_verdict(evidence)
    assert lines == ["No evidence snapshot was recorded for this item."]


def test_history_rows_carry_the_expansion(tmp_path):
    with demo_server(str(tmp_path / "s.log")) as port:
        _, history = get(port, "/?tab=history")
    assert history.count("Why was this safe?") == 2
    assert "No evidence snapshot was recorded" in history
    assert "All conditions hold." in history
