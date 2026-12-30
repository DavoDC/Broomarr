"""The confirm popup wraps its text, so it never needs a sideways scroll bar."""
import inspect

from gui import main


def test_confirm_text_wraps_in_a_wide_card():
    source = inspect.getsource(main._ask)
    assert "bm-nowrap" not in source
    assert "720px" in source
