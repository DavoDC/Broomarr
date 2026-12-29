"""UI overhaul: the dashboard's headline, tones, stat tiles, service dots and
hold preview are pure data computed from the cached scan. The page paints
exactly these; none of it can make anything deletable."""
import json

import pytest

from gui import tokens, view

DAY = 86400
DASHES = (chr(0x2014), chr(0x2013))


def test_tone_vocabulary_maps_to_declared_tokens_with_readable_contrast():
    assert set(tokens.TONES) >= {"safe", "blocked", "hold", "problem", "idle"}
    for tone in tokens.TONES:
        assert tokens.TONES[tone] in tokens.PALETTE
        assert tokens.contrast_ratio(tokens.TONES[tone], "bg-card") >= 4.5
    assert tokens.tone("safe") == "var(--safe)"
    with pytest.raises(KeyError):
        tokens.tone("nope")


def test_blocked_and_problem_tones_are_not_the_same_colour():
    assert tokens.TONES["blocked"] != tokens.TONES["problem"]
    assert tokens.TONES["problem"] == "red"


@pytest.mark.parametrize("kwargs,tone,words", [
    (dict(scanned=False, safe=0), "idle", "Not scanned"),
    (dict(scanned=True, safe=4), "safe", "4 items look safe"),
    (dict(scanned=True, safe=0), "idle", "Nothing needs you"),
])
def test_headline_says_what_is_safe_in_plain_words(kwargs, tone, words):
    text, got = view.headline(**kwargs)
    assert got == tone and words in text
    if kwargs["scanned"]:
        assert "nothing is deleted without you" in text.lower()


def test_headline_puts_a_problem_before_everything_else():
    text, tone = view.headline(True, 5, problem="Sonarr is unreachable")
    assert tone == "problem" and text.startswith("Sonarr is unreachable")


def test_headline_never_uses_dashes():
    for scanned in (True, False):
        text, _ = view.headline(scanned, 3, problem=None)
        assert not any(d in text for d in DASHES)


def test_service_dots_are_unchecked_until_a_check_has_run():
    dots = view.service_dots(None)
    assert [d["name"] for d in dots] == ["Sonarr", "Radarr", "Tautulli"]
    assert {d["tone"] for d in dots} == {"idle"}


def test_service_dots_use_green_for_up_and_red_for_down():
    results = [("Sonarr", True, "4 series"), ("Radarr", False, "refused"),
               ("Tautulli", True, "2 names"),
               ("watcher x", True, "matches")]
    dots = {d["name"]: d for d in view.service_dots(results)}
    assert dots["Sonarr"]["tone"] == "safe"
    assert dots["Radarr"]["tone"] == "problem"
    assert dots["Radarr"]["detail"] == "refused"
    assert len(dots) == 3


def test_a_down_service_dot_shows_a_short_label_not_the_whole_error():
    # The error banner already carries the full text and the fix steps;
    # repeating it beside the dot was the third copy on the page.
    long = "Sonarr at http://x did not respond as expected (URLError ...)"
    dots = {d["name"]: d for d in view.service_dots(
        [("Sonarr", False, long), ("Radarr", True, "3 movies")])}
    assert dots["Sonarr"]["shown"] == "not reachable"
    assert dots["Sonarr"]["detail"] == long
    assert dots["Radarr"]["shown"] == "3 movies"
