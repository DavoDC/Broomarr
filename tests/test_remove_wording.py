"""Removal wording: the Remove button is short with a full tooltip, and the
toast and the multi-select summary name the app the title left (Sonarr for
shows, Radarr for movies)."""
import pytest

pytest.importorskip("nicegui")

from gui import view  # noqa: E402


def _result(kinds_disk):
    disk = {str(i): outcome for i, (_, outcome) in enumerate(kinds_disk)}
    return {"removed": list(disk), "disk": disk}


def test_button_label_is_short():
    assert view.REMOVE_LABEL == "Remove"


def test_a_single_movie_toast_names_radarr():
    text, tone = view.removal_message(_result([("m", "freed")]), kinds=["movie"])
    assert text.startswith("Removed 1 movie from Radarr. Files are gone from disk.")
    assert tone == "positive"


def test_a_single_show_toast_names_sonarr():
    text, _ = view.removal_message(_result([("s", "freed")]), kinds=["tv"])
    assert text.startswith("Removed 1 show from Sonarr. Files are gone from disk.")


def test_several_shows_are_counted_in_the_plural():
    result = _result([("a", "freed"), ("b", "freed")])
    text, _ = view.removal_message(result, kinds=["tv", "tv"])
    assert text.startswith("Removed 2 shows from Sonarr.")


def test_a_mixed_removal_names_both_apps_with_counts():
    result = _result([("a", "freed"), ("b", "freed"), ("c", "freed")])
    text, _ = view.removal_message(result, kinds=["movie", "tv", "tv"])
    assert text.startswith(
        "Removed 1 movie from Radarr and 2 shows from Sonarr.")


def test_the_seerr_sentence_still_follows_the_app_sentence():
    result = _result([("m", "freed")])
    result["seerr"] = {"m": ("cleared", "")}
    text, _ = view.removal_message(result, kinds=["movie"])
    assert text.endswith("Cleared from Seerr.")
    assert "from Radarr" in text


def test_without_kinds_the_old_count_wording_stays():
    text, _ = view.removal_message(_result([("a", "freed"), ("b", "freed")]))
    assert text.startswith("Removed 2 item(s).")


def test_kinds_that_do_not_match_the_count_fall_back_to_item_wording():
    text, _ = view.removal_message(_result([("a", "freed")]), kinds=["tv", "movie"])
    assert text.startswith("Removed 1 item(s).")


def test_service_names_map_shows_to_sonarr_and_movies_to_radarr():
    assert view.service_name("tv") == "Sonarr"
    assert view.service_name("movie") == "Radarr"


def test_tooltip_for_a_show_names_sonarr_and_not_radarr():
    text = view.remove_tooltip("tv", seerr=False)
    assert text == ("Deletes the files from disk, removes it from Sonarr. "
                    "This cannot be undone.")


def test_tooltip_for_a_movie_names_radarr_and_not_sonarr():
    text = view.remove_tooltip("movie", seerr=False)
    assert "Radarr" in text and "Sonarr" not in text


def test_tooltip_mentions_seerr_only_when_seerr_is_configured():
    assert "Seerr" in view.remove_tooltip("movie", seerr=True)
    assert "Seerr" not in view.remove_tooltip("tv", seerr=False)
    assert view.remove_tooltip("movie", seerr=True) == (
        "Deletes the files from disk, removes it from Radarr and clears it "
        "in Seerr. This cannot be undone.")


@pytest.mark.parametrize("cfg,expected", [
    ({"seerr_url": "http://x", "seerr_api_key": "k"}, True),
    ({"seerr_url": "http://x"}, False),
    ({}, False),
])
def test_seerr_counts_as_configured_only_with_url_and_key(cfg, expected):
    assert view.seerr_configured(cfg) is expected


def test_the_summary_names_the_services_it_removed_from():
    assert view.services_for(["movie"]) == "Radarr"
    assert view.services_for(["movie", "tv"]) == "Radarr and Sonarr"
    assert view.services_for([]) == ""


@pytest.mark.parametrize("kind,app", [("tv", "Sonarr"), ("movie", "Radarr")])
def test_the_popup_path_names_the_right_app_for_each_kind(kind, app):
    # The popup builds its tooltip from these two calls, for every kind.
    assert view.service_name(kind) == app
    tip = view.remove_tooltip(kind, seerr=view.seerr_configured(
        {"seerr_url": "http://x", "seerr_api_key": "k"}))
    assert app in tip and "Seerr" in tip


def test_the_module_defines_service_names_only_once():
    import os
    path = os.path.join(os.path.dirname(view.__file__), "view.py")
    with open(path, encoding="utf-8") as fh:
        defs = [line for line in fh if line.startswith("SERVICE_NAMES =")]
    assert len(defs) == 1
