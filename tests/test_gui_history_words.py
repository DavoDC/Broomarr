"""History page wording: plain words, capital heading, DD/MM/YYYY."""
import inspect
import re

from gui import main, view


def test_history_reads_in_plain_words():
    assert "Append-only" not in inspect.getsource(main)
    facts = dict(view.history_detail({"kind": "tv", "removed_at": 86400})[0])
    assert re.fullmatch(r"\d\d/\d\d/\d{4} \d\d:\d\d", facts["Removed"])
