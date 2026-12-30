"""Layout pass: the Blocked tab is gone, the TV and Movies lists show only safe
items (no close-calls box), the toolbar reads Search, Sort, all left
aligned; the header carries the app icon and a 30px title, the Scan button is
normal size; poster cards carry no buttons.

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


def test_protected_sits_with_history_in_the_menu():
    assert ["protected", "history"] in [keys for _, keys in main.NAV_GROUPS]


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


def test_dashboard_counts_no_blocked_items():
    assert "blocked" not in _body(_read("status.py"), "def dashboard_stats(")


# -- 2. The "Show close calls" box is gone -------------------------------------

def test_close_calls_box_is_gone():
    main_src = _read("main.py")
    assert '"Show close calls"' not in main_src
    assert "show-close-calls" not in main_src
    assert "Show blocked items too" not in main_src
    assert "Show blocked items too" not in _read("view.py")


def test_no_note_line_pushes_the_cards_down():
    assert not hasattr(view, "CLOSE_CALLS_NOTE")
    assert "close-calls-note" not in _read("main.py")


# -- 3. Toolbar order, all left aligned -------------------------------------

def test_toolbar_reads_search_then_sort():
    body = _body(_read("main.py"), "def _build_review_table(")
    search = body.index("search = ui.input(")
    sort = body.index("sort = ui.select(")
    assert search < sort
    assert "show_all" not in body


def test_toolbar_pushes_nothing_to_the_far_right():
    body = _body(_read("main.py"), "def _build_review_table(")
    start = body.index('with ui.row().classes("w-full items-center bm-tools")')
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
    assert "font-size:16px" in body[body.index('chrome.tip_button(\n                "Scan"'):]
    assert "height:56px" not in body
    assert "font-size:18px;font-weight:700" not in body


# -- 5. Poster cards: no buttons on the poster ------------------------------

def test_card_has_no_buttons_and_the_poster_opens_the_popup():
    body = _body(_read("main.py"), "def _poster_tile(")
    assert "ui.button" not in body
    assert 'tile.on("click", press' in body and "open_popup(item)" in body
    assert 'tile.on("keydown.enter"' in body
    assert "bm-handle" not in _read("chrome.py")


def test_protect_is_offered_to_an_admin_on_a_listed_item():
    assert view.can_protect(True, False) is True
    assert view.can_protect(False, False) is False
    body = _body(_read("main.py"), "def _build_review_table(")
    assert "_item_popup(popup_body, popup, kind, item_," in body
    assert "do_remove, keep)" in body


def test_recheck_sits_bottom_left_of_services_with_its_time():
    source = _read("main.py")
    panel = source[source.index("data-testid=services"):
                   source.index("def paint_dots(")]
    button = panel.index('"Recheck"')
    assert panel.index("dots_row =") < button
    assert button < panel.index("checked_label =")
    assert "ui.space()" not in panel
