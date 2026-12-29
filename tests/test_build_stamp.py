"""Footer build stamp: "<sha> <h:mmam/pm>" at the bottom left of the sidebar,
the commit day only when the commit is not from today, DEMO kept, no app name.
The CLI build line (format_line) is unchanged and still names the app.
"""
import os
import re
from datetime import datetime, timedelta

import buildinfo
from gui import chrome

GUI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "gui")
ISO = "2026-12-29T19:54:10+00:00"
INFO = {"repo": "Broomarr", "sha": "a1b2c3d", "date": "2026-12-29",
        "committed_at": ISO}


def _read(name):
    with open(os.path.join(GUI, name), encoding="utf-8") as fh:
        return fh.read()


def _body(source, def_line):
    start = source.index(def_line)
    end = source.find("\ndef ", start + len(def_line))
    return source[start:end if end != -1 else len(source)]


def test_clock_is_twelve_hour_with_no_leading_zero_and_lowercase_suffix():
    assert buildinfo.clock_12h(datetime(2026, 12, 29, 0, 5)) == "12:05am"
    assert buildinfo.clock_12h(datetime(2026, 12, 29, 12, 30)) == "12:30pm"
    assert buildinfo.clock_12h(datetime(2026, 12, 29, 19, 54)) == "7:54pm"


def test_same_day_commit_shows_sha_and_time_only():
    moment = buildinfo.local_commit(ISO)
    assert buildinfo.footer_stamp(INFO, now=moment) == \
        "a1b2c3d %s" % buildinfo.clock_12h(moment)


def test_earlier_day_commit_gets_day_month_year_before_the_time():
    moment = buildinfo.local_commit(ISO)
    later = moment + timedelta(days=1)
    assert buildinfo.footer_stamp(INFO, now=later) == "a1b2c3d %s %s" % (
        moment.strftime("%d/%m/%Y"), buildinfo.clock_12h(moment))


def test_demo_marker_is_kept():
    moment = buildinfo.local_commit(ISO)
    assert buildinfo.footer_stamp(INFO, now=moment, demo=True).endswith(
        " DEMO")


def test_dirty_marker_attaches_to_the_sha_before_the_time():
    moment = buildinfo.local_commit(ISO)
    dirty = dict(INFO, dirty=True)
    assert buildinfo.footer_stamp(dirty, now=moment) == \
        "a1b2c3d+dirty %s" % buildinfo.clock_12h(moment)


def test_unknown_build_falls_back_to_build_unknown():
    info = {"repo": "Broomarr", "sha": "unknown", "date": "unknown",
            "committed_at": "unknown"}
    assert buildinfo.footer_stamp(info, now=datetime.now().astimezone()) == \
        "build unknown"


def test_stamp_never_names_the_app():
    moment = buildinfo.local_commit(ISO)
    for demo in (False, True):
        assert "Broomarr" not in buildinfo.footer_stamp(INFO, now=moment,
                                                        demo=demo)
    unknown = {"repo": "Broomarr", "sha": "unknown", "date": "unknown",
               "committed_at": "unknown"}
    assert "Broomarr" not in buildinfo.footer_stamp(
        unknown, now=moment)


def test_live_footer_is_the_stamp_shape_with_no_app_name():
    text = chrome.footer_text()
    assert "Broomarr" not in text
    assert re.fullmatch(
        r"build unknown|[0-9a-f]{7,40}(\+dirty)?( \d{2}/\d{2}/\d{4})? "
        r"\d{1,2}:\d{2}(am|pm)", text), text


def test_footer_sits_bottom_left_not_bottom_right():
    body = _body(_read("chrome.py"), "def render_footer(")
    assert "bottom:0;left:0" in body
    assert "right:0" not in body


def test_cli_build_line_still_names_the_app():
    assert buildinfo.format_line(
        {"repo": "Broomarr", "sha": "a1b2c3d", "date": "2026-12-29"}) == \
        "Broomarr a1b2c3d 2026-12-29"
