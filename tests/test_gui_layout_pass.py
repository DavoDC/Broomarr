"""Layout pass: the Blocked tab is gone, the TV and Movies box is "Show close
calls" with one note line, the toolbar reads Search, Sort, the box, all left
aligned; the header carries the app icon and a 30px title, the Scan button is
normal size; each poster card has one Handle button in place of Remove and
Protect.

The page is a NiceGUI closure, so the layout rules are checked on the source
text (the style of tests/test_gui_poster_grid.py) and the pure rules on
gui/view.py directly.
"""
import os

from gui import main, view

GUI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "gui")


def _read(name):
    with open(os.path.join(GUI, name), encoding="utf-8") as fh:
        return fh.read()


def _body(source, def_line):
    """The text from one def line to the next top-level def."""
    start = source.index(def_line)
    end = source.find("\ndef ", start + len(def_line))
    return source[start:end if end != -1 else len(source)]


# -- 1. The Blocked tab is gone ---------------------------------------------

def test_nav_has_no_blocked_tab_and_keeps_protected():
    keys = [key for _, group in main.NAV_GROUPS for key in group]
    assert "blocked" not in keys
    assert "protected" in keys


def test_blocked_tab_has_no_label_builder_or_state_or_helper():
    assert "blocked" not in main.TAB_LABELS
    assert "blocked" not in main.BUILDERS
    assert not hasattr(main, "_build_blocked")
    assert not hasattr(view, "blocked_rows")
    assert 'tab == "blocked"' not in _read("status.py")


def test_dashboard_still_counts_blocked_items():
    assert '"blocked": _count(tv, "blocked") + _count(movies, "blocked")' \
        in _read("status.py")


# -- 2. "Show close calls" and its one note line ----------------------------

def test_box_is_called_show_close_calls():
    body = _body(_read("main.py"), "def _build_review_table(")
    assert '"Show close calls"' in body
    assert "Show blocked items too" not in _read("main.py")
    assert "Show blocked items too" not in _read("view.py")


def test_close_call_note_is_the_exact_line():
    assert view.CLOSE_CALLS_NOTE == (
        "Close calls are not safe to remove yet. Open one to see why.")


def test_close_call_note_is_shown_under_the_toolbar_only_when_ticked():
    body = _body(_read("main.py"), "def _build_review_table(")
    note = body.index("view.CLOSE_CALLS_NOTE")
    assert note > body.index("data-testid=sort-%s"), "note must follow the toolbar"
    assert 'bind_visibility_from(show_all, "value")' in body[note:note + 200]


# -- 3. Toolbar order, all left aligned -------------------------------------

def test_toolbar_reads_search_then_sort_then_close_calls():
    body = _body(_read("main.py"), "def _build_review_table(")
    search = body.index("search = ui.input(")
    sort = body.index("sort = ui.select(")
    close = body.index("show_all = ui.checkbox(")
    assert search < sort < close


def test_toolbar_pushes_nothing_to_the_far_right():
    body = _body(_read("main.py"), "def _build_review_table(")
    start = body.index('with ui.row().classes("w-full items-center")')
    toolbar = body[start:body.index("# One popup per table")]
    for pushed in ("justify-between", "justify-end", "justify-around",
                   "ml-auto", "float-right"):
        assert pushed not in toolbar


# -- 4. Header: app icon, 30px title, normal Scan button --------------------

def test_header_puts_the_app_icon_beside_the_title_in_one_row():
    body = _body(_read("main.py"), "def index(")
    icon = body.index("src=/favicon.svg")
    title = body.index('ui.label("Broomarr")')
    assert icon < title
    assert "ui.row(" in body[icon - 300:title]


def test_title_is_thirty_two_pixels_and_the_largest_text():
    body = _body(_read("main.py"), "def index(")
    assert "font-size:32px" in body[body.index('ui.label("Broomarr")'):]


def test_scan_button_is_normal_size_not_a_big_block():
    body = _body(_read("main.py"), "def index(")
    assert "font-size:16px" in body[body.index('ui.button("Scan")'):]
    assert "height:56px" not in body
    assert "font-size:18px;font-weight:700" not in body


# -- 5. Poster cards: one Handle button -------------------------------------

def test_card_has_no_remove_or_protect_buttons():
    body = _body(_read("main.py"), "def _poster_tile(")
    for gone in ("card-remove", "card-protect", '"Remove"', '"Protect"'):
        assert gone not in body


def test_card_has_one_handle_button_for_every_item():
    body = _body(_read("main.py"), "def _poster_tile(")
    assert '"Handle"' in body
    assert 'aria-label="Handle"' in body
    assert "handle-%s-%s" in body
    assert "view.can_remove(" not in body


def test_handle_button_opens_the_same_popup_as_the_poster():
    body = _body(_read("main.py"), "def _poster_tile(")
    handle = body.index('"Handle"')
    assert "open_popup(item)" in body[handle:]


def test_protect_is_offered_to_an_admin_on_a_close_call():
    assert view.can_protect(True, False) is True
    assert view.can_protect(False, False) is False
    body = _body(_read("main.py"), "def _build_review_table(")
    assert "_item_popup(popup_body, popup, kind, item_," in body
    assert "do_remove, keep)" in body
