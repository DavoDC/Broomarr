"""SAFE-3: an item tagged `parents` in Sonarr or Radarr is judged by the
parents' Tautulli watch state, not the owner's. The tag scheme is not
defined anywhere upstream (the media-server survey found no parents tag),
so the reading here is fail-closed: a parents-tagged item blocks unless
the configured parents user's own history proves it safe, and both the tag
labels (`parents_tags`) and the user (`parents_watcher`) are configurable.
"""

import pytest

import broomarr
from test_reclaim import (CONFIG, NOW, LONG_AGO, build_fetch, episode,
                          history_row, movie_history_row, movie_row,
                          series_row)

TAGS = [{"id": 1, "label": "keep"}, {"id": 2, "label": "parents"},
        {"id": 3, "label": "Family"}]


def with_tags(fetch):
    def wrapped(url, headers=None):
        if url.endswith("/api/v3/tag"):
            return TAGS
        return fetch(url, headers)
    return wrapped


def tv_lib(tags, history, cfg=CONFIG):
    show = dict(series_row(), tags=tags)
    fetch = with_tags(build_fetch(
        series_list=[show], episodes_by_id={1: [episode(1, 1)]},
        history_rows=history))
    return broomarr.Library(cfg, fetch=fetch, now=NOW), show


def tv_verdict(lib, show):
    users = lib.users_for(show, lib.watch_index(), [show])
    return lib.verdict(show, users)


def movie_lib(tags, history, cfg=CONFIG):
    film = dict(movie_row(), tags=tags)
    fetch = with_tags(build_fetch(movies_list=[film],
                                  movie_history_rows=history))
    return broomarr.MovieLibrary(cfg, fetch=fetch, now=NOW), film


def movie_verdict(lib, film):
    index = lib.movie_watch_index()
    users = index.get(broomarr._movie_key(film), {})
    return lib.verdict(film, users)


def test_untagged_show_still_judged_by_the_owner():
    lib, show = tv_lib([], [history_row(user="Watcher")])
    assert tv_verdict(lib, show)[0] is True


def test_parents_tagged_show_blocks_when_only_the_owner_watched():
    lib, show = tv_lib([2], [history_row(user="Watcher")])
    safe, reasons = tv_verdict(lib, show)
    assert not safe
    assert any("Parents" in r for r in reasons)


def test_parents_tagged_show_passes_once_the_parents_watched_it():
    lib, show = tv_lib([2], [history_row(user="Parents")])
    assert tv_verdict(lib, show) == (True, [])


def test_parents_tagged_show_blocks_when_parents_missed_an_episode():
    show = dict(series_row(), tags=[2])
    fetch = with_tags(build_fetch(
        series_list=[show],
        episodes_by_id={1: [episode(1, 1), episode(1, 2)]},
        history_rows=[history_row(user="Parents", ep=1),
                      history_row(user="Watcher", ep=1),
                      history_row(user="Watcher", ep=2)]))
    lib = broomarr.Library(CONFIG, fetch=fetch, now=NOW)
    safe, reasons = tv_verdict(lib, show)
    assert not safe
    assert any("Parents never watched" in r for r in reasons)


def test_parents_tag_is_case_insensitive_and_cheap_pass_agrees():
    tags = [{"id": 2, "label": "PARENTS"}]
    show = dict(series_row(), tags=[2])
    fetch = with_tags(build_fetch(
        series_list=[show], episodes_by_id={1: [episode(1, 1)]},
        history_rows=[history_row(user="Watcher")]))
    lib = broomarr.Library(CONFIG, fetch=lambda u, h=None: (
        tags if u.endswith("/api/v3/tag") else fetch(u, h)), now=NOW)
    users = lib.users_for(show, lib.watch_index(), [show])
    assert not lib.verdict(show, users, deep=False)[0]


def test_parents_names_are_configurable():
    cfg = dict(CONFIG, parents_tags=["family"], parents_watcher="Parent")
    lib, show = tv_lib([3], [history_row(user="Parent")], cfg=cfg)
    assert tv_verdict(lib, show) == (True, [])
    lib, show = tv_lib([3], [history_row(user="Parents")], cfg=cfg)
    assert not tv_verdict(lib, show)[0]
    # the default label no longer applies once parents_tags is set
    lib, show = tv_lib([2], [history_row(user="Watcher")], cfg=cfg)
    assert tv_verdict(lib, show)[0] is True


def test_malformed_parents_config_falls_back_to_defaults_not_off():
    cfg = dict(CONFIG, parents_tags="parents", parents_watcher=7)
    lib, show = tv_lib([2], [history_row(user="Watcher")], cfg=cfg)
    assert not tv_verdict(lib, show)[0]


def test_parents_tagged_show_with_no_parents_user_in_history_blocks():
    lib, show = tv_lib([2], [])
    assert not tv_verdict(lib, show)[0]


def test_movie_parents_tagged_blocks_until_parents_watched():
    lib, film = movie_lib([2], [movie_history_row(user="Watcher")])
    safe, reasons = movie_verdict(lib, film)
    assert not safe
    assert any("Parents" in r for r in reasons)
    lib, film = movie_lib([2], [movie_history_row(user="Parents")])
    assert movie_verdict(lib, film) == (True, [])


def test_movie_untagged_still_judged_by_the_owner():
    lib, film = movie_lib([], [movie_history_row(user="Watcher")])
    assert movie_verdict(lib, film)[0] is True


def test_keep_tag_still_outranks_a_parents_tag():
    lib, show = tv_lib([1, 2], [history_row(user="Parents")])
    safe, reasons = tv_verdict(lib, show)
    assert not safe and "never selected" in reasons[0]


# --- display follows the judge: parents items name the parents watcher ---

def test_dry_run_report_names_the_parents_watcher_for_a_parents_item():
    import dry_run_report
    lib, show = tv_lib([2], [history_row(user="Parents")])
    safe, blocked, _, _ = dry_run_report.evaluate(lib)
    assert [i["watcher_matched"] for i in safe] == ["Parents"]
    assert safe[0]["last_watched"] is not None
    text = dry_run_report._render_safe(lib, safe[0])
    assert "(matched 'Parents')" in text and "'Watcher'" not in text


def test_dry_run_report_still_names_the_owner_for_an_untagged_item():
    import dry_run_report
    lib, show = tv_lib([], [history_row(user="Watcher")])
    safe, _, _, _ = dry_run_report.evaluate(lib)
    assert safe[0]["watcher_matched"] == "Watcher"


def test_explain_safe_message_names_the_parents_watcher(capsys):
    lib, show = tv_lib([2], [history_row(user="Parents")])
    users = lib.users_for(show, lib.watch_index(), [show])
    broomarr.explain(lib, show, users)
    out = capsys.readouterr().out
    assert "VERDICT: safe to delete - Parents finished" in out


def test_explain_safe_message_names_the_owner_when_untagged(capsys):
    lib, show = tv_lib([], [history_row(user="Watcher")])
    users = lib.users_for(show, lib.watch_index(), [show])
    broomarr.explain(lib, show, users)
    assert "safe to delete - Watcher finished" in capsys.readouterr().out


def test_gui_movie_item_shows_the_parents_last_watched():
    import sys, os
    sys.path.insert(0, os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))
    from gui import data
    lib, film = movie_lib([2], [movie_history_row(user="Parents")])
    safe, _, _ = data._gather_movies(lib)
    assert safe[0]["watcher_matched"] == "Parents"
    assert safe[0]["last_watched"] is not None
