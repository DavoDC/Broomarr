"""Speed: review tables paint the first BATCH posters and a 'Show more'
button adds the next batch. Search and sort run over every item before the
page is cut, so nothing is hidden from them."""
from gui import view


def _items(n):
    return [{"id": str(i), "title": "Film %04d" % i, "size_gb": float(i)}
            for i in range(n)]


def test_batch_is_about_sixty_cards():
    assert view.BATCH == 60


def test_page_shows_the_first_batch_and_counts_the_rest():
    items = _items(450)
    shown, left = view.page(items, 60)
    assert shown == items[:60]
    assert left == 390


def test_page_of_a_short_list_shows_all_and_nothing_left():
    items = _items(12)
    shown, left = view.page(items, 60)
    assert shown == items
    assert left == 0


def test_sort_runs_over_every_item_before_the_page_is_cut():
    items = _items(450)
    ordered = view.filter_sort(items, "", "size", True)
    shown, left = view.page(ordered, 60)
    # The largest film (id 449) is on the first page, even though it sat
    # at the end of the scan order.
    assert shown[0]["id"] == "449"
    assert left == 390


def test_search_runs_over_every_item_before_the_page_is_cut():
    items = _items(450)
    found = view.filter_sort(items, "Film 0449", "size", True)
    shown, left = view.page(found, 60)
    assert [i["id"] for i in shown] == ["449"]
    assert left == 0


def _tv_state(n):
    return {"rows": [{"id": str(i), "verdict": "safe"} for i in range(n)]}


def _painted(ids):
    return "".join('data-testid":"row-tv-%s"' % i for i in ids)


def test_ui_check_accepts_the_first_batch_with_show_more():
    from gui import ui_check
    html = _painted(range(60)) + 'data-testid":"show-more-tv"'
    assert ui_check.compare_rows("tv", _tv_state(450), html) == []


def test_ui_check_flags_a_long_list_with_no_show_more_button():
    from gui import ui_check
    problems = ui_check.compare_rows("tv", _tv_state(450), _painted(range(60)))
    assert any("show-more" in p for p in problems)
