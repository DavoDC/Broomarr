"""History page wording: plain words, capital heading, DD/MM/YYYY."""
import inspect

from gui import main


def test_history_reads_in_plain_words():
    source = inspect.getsource(main)
    assert "Append-only" not in source
    assert "Why was this safe?" in source
    assert "%d/%m/%Y %H:%M" in source
