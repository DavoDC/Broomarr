"""Summary chips beside the TV Shows and Movies titles (UI pass item 1).

The chip reuses the Dashboard's stat tiles (status.dashboard_stats), so the
numbers cannot drift from the Dashboard cards. Declutter: the chip shows the
safe count and its size only; no library total and no blocked count.
"""
from gui import status, view

TILES = [
    {"id": "tv-safe", "label": "safe to remove", "value": "3", "tone": "safe"},
    {"id": "tv-reclaimable", "label": "reclaimable", "value": "41.5 GB",
     "tone": "size"},
]


def test_chip_is_safe_count_and_size_only():
    assert view.summary_chips(TILES) == [("3 safe", "safe"),
                                         ("41.5 GB", "size")]


def test_every_dashboard_size_has_the_size_tone():
    scan = {key: {"safe": [{"size_gb": 2.0}]} for key in ("tv", "movies")}
    for tiles in status.dashboard_stats(scan).values():
        assert [t["tone"] for t in tiles] == ["safe", "size"]


def test_movie_chip_is_the_same_shape():
    movies = [{"id": "movies-" + tail, "label": label, "value": value,
               "tone": tone} for tail, label, value, tone in (
        ("safe", "safe to remove", "1", "safe"),
        ("reclaimable", "reclaimable", "2.0 GB", "size"))]
    assert view.summary_chips(movies) == [("1 safe", "safe"),
                                          ("2.0 GB", "size")]


def test_no_scan_means_no_chips():
    assert view.summary_chips([]) == []
    assert view.summary_chips(status.dashboard_stats(None)["tv"]) == []


def test_chip_comes_from_the_dashboard_tiles():
    scan = {"tv": {"total": 5,
                   "safe": [{"size_gb": 2.0}, {"size_gb": 1.5}],
                   "blocked": [{"size_gb": 9.0}] * 3}}
    tiles = status.dashboard_stats(scan)["tv"]
    assert view.summary_chips(tiles) == [("2 safe", "safe"),
                                         ("3.5 GB", "size")]
