"""Every control on a review tab, pressed in a NiceGUI user simulation: each
Sort field in both directions, the direction button, search and its clear,
the Watched and Unwatched toggle both ways, and Select on and off. After each
press the order must match the rule, and the list body (the title row and the
posters) must still be on the page. Remove is never pressed: the store's
remove is replaced with one that fails the test if it is ever called.
"""
import asyncio

import pytest

pytest.importorskip("nicegui")

from nicegui import ui  # noqa: E402
from nicegui.testing import user_simulation  # noqa: E402
from nicegui.testing.user_interaction import UserInteraction  # noqa: E402

from gui import data, demo, main, view  # noqa: E402


@pytest.fixture()
def store(tmp_path, monkeypatch):
    previous = data.config.STATE_DIR
    built, _services = demo.build(str(tmp_path))

    def never_remove(*args, **kwargs):
        raise AssertionError("the controls test must never remove a title")

    monkeypatch.setattr(built, "remove", never_remove)
    monkeypatch.setattr(main, "STORE", built)
    # Select is an admin control: the test is an admin, as a signed-in owner is.
    monkeypatch.setattr(main.auth, "is_admin", lambda: True)
    yield built
    data.config.set_state_dir(previous)


def _walk(element):
    """Every element under `element`, in page order."""
    yield element
    for child in element.default_slot.children:
        yield from _walk(child)


def _testid(el):
    return str(el._props.get("data-testid", ""))


def _one(user, kind, testid):
    """The one visible element of `kind` with this data-testid, as an
    interaction (click, type) the simulated user can perform."""
    found = [el for el in user.find(kind=kind).elements if _testid(el) == testid]
    assert len(found) == 1, "expected one %s named %s" % (kind.__name__, testid)
    return UserInteraction(user, set(found), kind)


def _element(user, kind, testid):
    return _one(user, kind, testid).elements.pop()


def _page(holder):
    return list(_walk(holder["content"]))


def _rows(holder, kind="tv"):
    prefix = "row-%s-" % kind
    return [_testid(el)[len(prefix):] for el in _page(holder)
            if _testid(el).startswith(prefix)]


def _body_present(holder):
    """The list body survives a control press: its title row is still there."""
    return any(_testid(el) == "title-row" for el in _page(holder))


def _run(monkeypatch, scenario):
    """Build the TV Shows review tab in a page and run `scenario(user, holder)`."""
    clients = []
    holder = {}

    def root():
        client = ui.context.client
        clients.append(client.id)
        with ui.column() as content:
            pass
        holder["content"] = content
        main.tab_state_for(client.id).update(
            container=content, key="tv", view="watched", page=client)
        main.build_active_tab(client.id)

    async def go():
        async with user_simulation(root) as user:
            await user.open("/")
            await asyncio.sleep(0)
            return await scenario(user, holder)

    try:
        return asyncio.run(go())
    finally:
        for client_id in clients:
            main.forget_client(client_id)


async def _press(user, kind, testid):
    _one(user, kind, testid).click()
    await asyncio.sleep(0)


async def _pick_view(user, holder, name):
    await _press(user, ui.button, "view-%s" % name)
    await asyncio.sleep(0)
    assert _body_present(holder)


async def _set_field(user, holder, key):
    _element(user, ui.select, "sort-tv").set_value(key)
    await asyncio.sleep(0)
    assert _body_present(holder)


async def _search(user, holder, text):
    _element(user, ui.input, "search-tv").set_value(text)
    await asyncio.sleep(0)
    assert _body_present(holder)


def _items(store, which):
    scan = store.load_cached_scan()["tv"]
    return scan["stale"] if which == "unwatched" else scan["safe"]


def _expected(store, which, field, descending):
    items = _items(store, which)
    return [str(i["id"]) for i in view.filter_sort(items, "", field, descending)]


@pytest.mark.parametrize("which,field", [
    ("watched", "size"), ("watched", "title"), ("watched", "watched"),
    ("unwatched", "size"), ("unwatched", "title"), ("unwatched", "unwatched"),
])
@pytest.mark.parametrize("reverse", [False, True])
def test_each_sort_field_runs_in_both_directions(
        monkeypatch, store, which, field, reverse):
    # Picking a field sets its natural direction; the arrow reverses it.
    descending = view.natural_direction(field) != reverse

    async def scenario(user, holder):
        if which == "unwatched":
            await _pick_view(user, holder, "unwatched")
        await _set_field(user, holder, field)
        if reverse:
            await _press(user, ui.button, "sort-direction-tv")
        return _rows(holder)

    rows = _run(monkeypatch, scenario)
    expected = _expected(store, which, field, descending)
    assert rows == expected and rows
    assert sorted(rows) == sorted(_expected(store, which, field, True))


def test_picking_title_sorts_a_to_z_and_the_arrow_and_tip_follow(monkeypatch, store):
    async def scenario(user, holder):
        await _set_field(user, holder, "title")
        button = _element(user, ui.button, "sort-direction-tv")
        tip = next(c for c in button.default_slot.children
                   if isinstance(c, ui.tooltip)).text
        return _rows(holder), button._props.get("icon"), tip

    rows, icon, tip = _run(monkeypatch, scenario)
    assert rows == _expected(store, "watched", "title", False) and rows
    assert icon == "arrow_upward"
    assert tip == "Sorted: Title A-Z. Press to reverse."


def test_picking_size_after_title_is_largest_first_again(monkeypatch, store):
    async def scenario(user, holder):
        await _set_field(user, holder, "title")
        await _set_field(user, holder, "size")
        button = _element(user, ui.button, "sort-direction-tv")
        return _rows(holder), button._props.get("icon")

    rows, icon = _run(monkeypatch, scenario)
    assert rows == _expected(store, "watched", "size", True)
    assert icon == "arrow_downward"


def test_sort_menu_and_its_arrow_share_one_row_that_never_wraps(monkeypatch, store):
    async def scenario(user, holder):
        select = _element(user, ui.select, "sort-tv")
        button = _element(user, ui.button, "sort-direction-tv")
        return select.parent_slot.parent, button.parent_slot.parent

    select_row, button_row = _run(monkeypatch, scenario)
    assert select_row is button_row
    assert "no-wrap" in select_row.classes


def test_the_default_sort_is_size_largest_first(monkeypatch, store):
    async def scenario(user, holder):
        return _rows(holder), _element(user, ui.select, "sort-tv").value

    rows, value = _run(monkeypatch, scenario)
    assert value == "size"
    assert rows == _expected(store, "watched", "size", True)


def test_the_unwatched_view_opens_longest_unwatched_first(monkeypatch, store):
    async def scenario(user, holder):
        await _pick_view(user, holder, "unwatched")
        return _rows(holder), _element(user, ui.select, "sort-tv").value

    rows, value = _run(monkeypatch, scenario)
    assert value == "unwatched"
    assert rows == _expected(store, "unwatched", "unwatched", True) and rows


def test_the_direction_button_says_which_way_it_runs(monkeypatch, store):
    async def scenario(user, holder):
        button = _element(user, ui.button, "sort-direction-tv")
        before = button._props.get("icon")
        await _press(user, ui.button, "sort-direction-tv")
        after = button._props.get("icon")
        tip = next(c for c in button.default_slot.children
                   if isinstance(c, ui.tooltip)).text
        return before, after, tip

    before, after, tip = _run(monkeypatch, scenario)
    assert before == "arrow_downward" and after == "arrow_upward"
    assert tip == "Sorted: Smallest first. Press to reverse."


def test_undated_titles_stay_last_in_both_directions(monkeypatch, store):
    unwatched = _items(store, "unwatched")
    dated = [i for i in unwatched
             if i.get("last_watched") or i.get("arrived")]
    undated = [i for i in unwatched
               if not (i.get("last_watched") or i.get("arrived"))]
    if not undated:
        pytest.skip("the demo has no undated Unwatched title")

    async def scenario(user, holder):
        await _pick_view(user, holder, "unwatched")
        await _set_field(user, holder, "unwatched")
        longest = _rows(holder)
        await _press(user, ui.button, "sort-direction-tv")
        shortest = _rows(holder)
        return longest, shortest

    longest, shortest = _run(monkeypatch, scenario)
    tail = [str(i["id"]) for i in undated]
    assert longest[-len(tail):] == tail and shortest[-len(tail):] == tail
    assert len(dated) + len(undated) == len(longest)


def test_search_narrows_then_clear_restores_the_list(monkeypatch, store):
    everything = _expected(store, "watched", "size", True)
    title = _items(store, "watched")[0]["title"]

    async def scenario(user, holder):
        await _search(user, holder, title[:4])
        narrowed = _rows(holder)
        await _search(user, holder, "")
        restored = _rows(holder)
        return narrowed, restored

    narrowed, restored = _run(monkeypatch, scenario)
    assert narrowed and set(narrowed) < set(everything)
    assert restored == everything


def test_search_with_no_match_keeps_the_list_body(monkeypatch, store):
    async def scenario(user, holder):
        await _search(user, holder, "no title is called this zzqx")
        return _rows(holder), _body_present(holder)

    rows, body = _run(monkeypatch, scenario)
    assert rows == [] and body


def test_the_toggle_goes_both_ways_and_each_list_is_its_own(monkeypatch, store):
    async def scenario(user, holder):
        watched = _rows(holder)
        await _pick_view(user, holder, "unwatched")
        unwatched = _rows(holder)
        await _pick_view(user, holder, "watched")
        back = _rows(holder)
        return watched, unwatched, back

    watched, unwatched, back = _run(monkeypatch, scenario)
    assert watched == _expected(store, "watched", "size", True)
    assert unwatched == _expected(store, "unwatched", "unwatched", True)
    assert back == watched
    assert not set(watched) & set(unwatched)


def test_the_unwatched_view_offers_its_own_sort_field(monkeypatch, store):
    async def scenario(user, holder):
        await _pick_view(user, holder, "unwatched")
        select = _element(user, ui.select, "sort-tv")
        return set(select.options)

    options = _run(monkeypatch, scenario)
    assert options == {"size", "title", "unwatched"}


def test_select_turns_on_and_off_without_removing(monkeypatch, store):
    async def scenario(user, holder):
        await _press(user, ui.button, "select-tv")
        on = _element(user, ui.button, "select-tv").text
        body_on = _body_present(holder)
        await _press(user, ui.button, "select-tv")
        off = _element(user, ui.button, "select-tv").text
        return on, off, body_on, _body_present(holder), _rows(holder)

    on, off, body_on, body_off, rows = _run(monkeypatch, scenario)
    assert on == "Done selecting" and off == "Select"
    assert body_on and body_off
    assert rows == _expected(store, "watched", "size", True)
