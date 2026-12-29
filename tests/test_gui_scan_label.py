"""Sidebar line under Scan: the time of the last scan, not 'scanned today'."""
import datetime

from gui import view

NOW = datetime.datetime(2026, 12, 29, 20, 0)


def test_a_scan_earlier_today_shows_the_clock_time():
    when = datetime.datetime(2026, 12, 29, 18, 30)
    assert view.scan_label(when, NOW) == "Last scan 6:30 pm"


def test_a_scan_yesterday_says_yesterday():
    when = datetime.datetime(2026, 12, 28, 18, 30)
    assert view.scan_label(when, NOW) == "Last scan yesterday 6:30 pm"


def test_an_older_scan_shows_day_and_month():
    when = datetime.datetime(2026, 12, 27, 18, 30)
    assert view.scan_label(when, NOW) == "Last scan 27/12 6:30 pm"


def test_midnight_and_morning_use_am_and_twelve_hour_clock():
    when = datetime.datetime(2026, 12, 29, 0, 5)
    assert view.scan_label(when, NOW) == "Last scan 12:05 am"
    when = datetime.datetime(2026, 12, 29, 9, 7)
    assert view.scan_label(when, NOW) == "Last scan 9:07 am"


def test_no_scan_yet_says_so():
    assert view.scan_label(None, NOW) == "Not scanned yet"


def test_sidebar_line_comes_from_the_cached_scan(tmp_path):
    """The store reads the cached scan's time and labels it, so the sidebar
    never says 'scanned today' again."""
    from gui import config, demo
    old = config.STATE_DIR
    try:
        store, _ = demo.build(str(tmp_path))
        scanned = datetime.datetime.fromtimestamp(
            store.load_cached_scan()["scanned_at"])
        now = scanned + datetime.timedelta(hours=1)
        line = store.scan_line(now)
        assert line == view.scan_label(scanned, now)
        assert line.startswith("Last scan ") and "scanned" not in line
    finally:
        config.set_state_dir(old)


def test_sidebar_line_with_no_cached_scan(tmp_path):
    from gui import config, demo
    old = config.STATE_DIR
    try:
        store, _ = demo.build(str(tmp_path), scenario="never-scanned")
        assert store.scan_line(NOW) == "Not scanned yet"
    finally:
        config.set_state_dir(old)
