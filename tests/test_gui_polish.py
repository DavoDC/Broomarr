"""GUI-35: the RECLAIM group and the two Hold Queue lists read as
deliberate, the group label is legible, a header bar exists and dark mode
is enabled once."""
import os

import pytest

pytest.importorskip("nicegui")

from gui import tokens, view  # noqa: E402
from gui_server import demo_server, get  # noqa: E402

MAIN = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "gui", "main.py")


def test_reclaim_label_is_styled_apart_from_review():
    review = view.group_label_style("REVIEW")
    reclaim = view.group_label_style("RECLAIM")
    assert review != reclaim
    assert "var(--amber)" in reclaim and "var(--amber)" not in review


def test_hold_lists_use_distinct_styles():
    on_hold = view.hold_section_style("on-hold")
    ready = view.hold_section_style("ready")
    assert on_hold["header"] != ready["header"]
    assert on_hold["row"] != ready["row"]


@pytest.mark.parametrize("fg", ["text-group", "amber"])
def test_group_label_colours_meet_4_5_to_1_on_the_sidebar(fg):
    assert tokens.contrast_ratio(fg, "bg-sidebar") >= 4.5


def test_group_label_uses_the_accessible_token_not_the_old_grey():
    assert "var(--text-group)" in view.group_label_style("REVIEW")


def test_dark_mode_is_set_once_by_ui_run_not_also_in_index():
    with open(MAIN, encoding="utf-8") as fh:
        src = fh.read()
    assert "dark_mode(" not in src
    assert src.count("dark=True") == 2  # run() and run_demo()


def test_header_bar_and_hold_sections_are_served(tmp_path):
    with demo_server(str(tmp_path / "s.log")) as port:
        _, hold = get(port, "/?tab=hold")
        _, tv = get(port, "/?tab=tv")
    assert "\"data-testid\":\"header-bar\"" in hold
    assert "RECLAIM / Hold Queue" in hold
    assert "REVIEW / TV Shows" in tv
    assert "\"data-testid\":\"section-on-hold\"" in hold
    assert "\"data-testid\":\"section-ready\"" in hold
