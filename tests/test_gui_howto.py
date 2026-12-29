"""GUI-30: an in-app "How it works" page for a non-technical friend."""
import re

import pytest

pytest.importorskip("nicegui")

from gui import main, view  # noqa: E402
from gui_server import demo_server, get  # noqa: E402


def _text():
    return " ".join(h + " " + " ".join(ps) for h, ps in view.HOWTO_SECTIONS)


def test_howto_is_reachable_from_the_nav():
    keys = [k for _, ks in main.NAV_GROUPS for k in ks]
    assert "howto" in keys
    assert main.TAB_LABELS["howto"] == "How it works"
    assert view.TAB_ICONS["howto"]
    assert "howto" in main.BUILDERS


@pytest.mark.parametrize("word", ["Scan", "Open", "Remove"])
def test_howto_explains_each_step_in_a_heading(word):
    assert any(word in h for h, _ in view.HOWTO_SECTIONS)


def test_howto_says_nothing_is_deleted_until_delete_is_pressed():
    text = _text()
    assert "Nothing is deleted until you tick Delete this from disk and press Remove." in text
    assert "REMOVE" not in text
    assert "hold" not in text.lower()


def test_howto_names_nothing_private():
    text = _text()
    assert not re.search(r"[A-Za-z]:\|/Users/|https?://|\.local\b", text)
    assert "config.json" not in text


def test_howto_page_is_served_with_its_sections(tmp_path):
    with demo_server(str(tmp_path / "s.log")) as port:
        status, body = get(port, "/?tab=howto")
    assert status == 200
    assert "How it works" in body
    assert "tab-howto" in body


def test_howto_draws_the_three_steps_in_order():
    assert [h for h, _, _ in view.HOWTO_STEPS] == [
        "Scan", "Open", "Remove"]


def test_howto_stays_short():
    assert len(_text().split()) < 100
