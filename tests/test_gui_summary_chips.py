"""Summary chips beside the TV Shows and Movies titles (UI pass item 1).

The chips reuse the Dashboard's stat tiles (status.dashboard_stats), so the
numbers cannot drift from the Dashboard cards.
"""
from gui import status, view

TILES = [
    {"id": "tv-total", "label": "series in Sonarr", "value": "12", "tone": "idle"},
    {"id": "tv-safe", "label": "safe to remove", "value": "3", "tone": "safe"},
    {"id": "tv-blocked", "label": "blocked", "value": "9", "tone": "blocked"},
    {"id": "tv-reclaimable", "label": "reclaimable", "value": "41.5 GB", "tone": "safe"},
]


def test_chips_are_safe_size_total_blocked_in_that_order():
    assert view.summary_chips(TILES) == [
        ("3 safe, 41.5 GB", "safe"),
        ("12 series in Sonarr", "idle"),
        ("9 blocked", "blocked"),
    ]


def test_movie_total_chip_names_radarr():
    movies = [{"id": "movies-" + tail, "label": label, "value": value,
               "tone": tone} for tail, label, value, tone in (
        ("total", "movies in Radarr", "4", "idle"),
        ("safe", "safe to remove", "1", "safe"),
        ("blocked", "blocked", "3", "blocked"),
        ("reclaimable", "reclaimable", "2.0 GB", "safe"))]
    assert ("4 movies in Radarr", "idle") in view.summary_chips(movies)


def test_no_scan_means_no_chips():
    assert view.summary_chips([]) == []
    assert view.summary_chips(status.dashboard_stats(None)["tv"]) == []


def test_chips_come_from_the_dashboard_tiles():
    scan = {"tv": {"total": 5,
                   "safe": [{"size_gb": 2.0}, {"size_gb": 1.5}],
                   "blocked": [{"size_gb": 9.0}] * 3}}
    tiles = status.dashboard_stats(scan)["tv"]
    assert view.summary_chips(tiles) == [
        ("2 safe, 3.5 GB", "safe"),
        ("5 series in Sonarr", "idle"),
        ("3 blocked", "blocked"),
    ]
