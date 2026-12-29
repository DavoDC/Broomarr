"""The dashboard health check can finish after the user has left the
dashboard. Painting into the deleted row then raised 'element has been
deleted but is still being used'. The guard must say no in that case."""
import pytest

pytest.importorskip("nicegui")

from gui import main  # noqa: E402


class _Element:
    def __init__(self, deleted):
        self.is_deleted = deleted


def test_guard_allows_painting_while_the_row_is_on_screen():
    assert main._still_shown(_Element(False), _Element(False)) is True


def test_guard_refuses_once_any_element_is_deleted():
    assert main._still_shown(_Element(False), _Element(True)) is False
    assert main._still_shown(_Element(True)) is False
