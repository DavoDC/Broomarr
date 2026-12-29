"""The popup's watch line: days come from last_watched when the scan did not
record days_since_watched, and dates read DD/MM/YYYY."""
import datetime

from gui import view

TODAY = datetime.date(2026, 12, 29)


def test_days_come_from_the_last_watched_date():
    assert view._days_since("2026-11-19", TODAY) == 40
    assert view.how_long_ago(40) == "5 weeks ago"


def test_days_are_none_without_a_usable_date():
    assert view._days_since(None, TODAY) is None
    assert view._days_since("not a date", TODAY) is None


def test_popup_line_uses_last_watched_when_days_are_missing():
    item = {"safe": True, "last_watched": "2026-11-19"}
    texts = [text for met, text in view.condition_lines("tv", item)]
    line = [t for t in texts if t.startswith("Last episode watched")]
    assert line and "date not recorded" not in line[0]


def test_date_not_recorded_only_when_there_is_no_date():
    item = {"safe": True}
    texts = [text for met, text in view.condition_lines("tv", item)]
    assert any("date not recorded" in t for t in texts)


def test_popup_dates_read_day_month_year():
    assert view._day_text("2026-11-19") == "19/11/2026"
    assert view._day_text("not a date") == "not a date"
    facts = dict(view.evidence_facts("tv", {"last_watched": "2026-11-19",
                                            "size_gb": 1.0}))
    assert facts["Last watched"] == "19/11/2026"
