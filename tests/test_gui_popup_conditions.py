"""Item popup wording (UI pass item 2): the safe conditions, the short blocked
reasons, the watch date moved into Details, and the Protect confirm text.
Pure view functions only; no NiceGUI, no service."""
import pytest

from gui import view


def tv_safe(**changes):
    item = {"title": "Example", "size_gb": 1.0, "safe": True, "reasons": [],
            "episodes_on_disk": 4, "episodes_watched": 4,
            "last_watched": "2026-12-23", "days_since_watched": 5}
    item.update(changes)
    return item


def movie_safe(**changes):
    item = {"title": "Example", "size_gb": 1.0, "safe": True, "reasons": [],
            "last_watched": "2026-12-23", "days_since_watched": 5}
    item.update(changes)
    return item


def test_safe_tv_conditions_are_exactly_three_plain_lines():
    assert view.condition_lines("tv", tv_safe()) == [
        (True, "All 4 episodes watched"),
        (True, "Series ended, nothing left to air"),
        (True, "Every episode is on disk"),
    ]


def test_watch_history_line_is_gone_from_every_safe_kind():
    texts = [text for _, text in view.condition_lines("tv", tv_safe())
             + view.condition_lines("movie", movie_safe())]
    assert not any("Watch history found" in text for text in texts)
    assert not any("ago" in text for text in texts)


def test_specials_line_is_a_separate_muted_note():
    assert view.TV_SPECIALS_NOTE == "Specials not counted"
    assert "Specials not counted" not in [
        text for _, text in view.condition_lines("tv", tv_safe())]


def test_safe_movie_conditions_are_two_plain_lines():
    assert view.condition_lines("movie", movie_safe()) == [
        (True, "Watched to the end"),
        (True, "Released and on disk"),
    ]


def test_watch_date_moves_to_details_with_days_in_brackets():
    facts = dict(view.evidence_facts("tv", tv_safe()))
    assert facts["Last watched"] == "23/12/2026 (5 days ago)"


def test_watch_date_says_today_on_day_zero():
    facts = dict(view.evidence_facts("movie", movie_safe(days_since_watched=0)))
    assert facts["Last watched"] == "23/12/2026 (today)"


@pytest.mark.parametrize("reason, short", [
    ("no watch history at all - cannot confirm anyone finished it",
     "No watch history"),
    ("Someone has no watch history for this show", "No watch history"),
    ("Someone has no watch history for this movie", "No watch history"),
    ("Someone started but never finished this movie", "Never finished"),
    ("still airing (continuing) - more episodes are coming", "Still airing"),
    ("3 aired episode(s) never downloaded: S01E01, S01E02, S01E03",
     "3 aired episodes not downloaded"),
    ("1 aired episode(s) never downloaded: S01E01",
     "1 aired episode not downloaded"),
    ("Someone never watched 2 episode(s) on disk: S01E01, S01E02",
     "2 episodes never watched"),
    ("2 episode(s) not yet aired", "2 episodes not yet aired"),
    ("no file on disk", "No file on disk"),
    ("not yet released (status: announced)", "Not released yet"),
    ("no last-view timestamp - cannot tell when it was watched",
     "Watch date not recorded"),
])
def test_blocked_reasons_show_short_plain_text(reason, short):
    assert view.short_reason(reason) == short


def test_unknown_reason_passes_through_unchanged():
    assert view.short_reason("something new the scan says") == \
        "something new the scan says"


def test_blocked_popup_lines_use_short_text():
    item = {"title": "Example", "size_gb": 1.0, "safe": False,
            "reasons": ["still airing (continuing) - more episodes are coming",
                        "Someone never watched 2 episode(s) on disk: S01E01"]}
    assert view.condition_lines("tv", item) == [
        (False, "Still airing"), (False, "2 episodes never watched")]


def test_protect_confirm_text_is_the_short_line():
    assert view.KEEP_DETAIL == (
        "Stays on disk and gets a keep tag in Sonarr or Radarr. "
        "Undo it on the Protected tab.")


@pytest.mark.parametrize("item,expected", [
    ({"specials_unwatched": 2}, "Also deletes 2 unwatched specials"),
    ({"specials_unwatched": 1}, "Also deletes 1 unwatched special"),
    ({"specials_unwatched": 0}, None),
    ({"specials_unwatched": None}, view.TV_SPECIALS_NOTE),
    ({}, view.TV_SPECIALS_NOTE),
])
def test_popup_says_what_specials_the_delete_takes(item, expected):
    assert view.specials_note(item) == expected
