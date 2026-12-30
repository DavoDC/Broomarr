"""A removal clears Seerr only after the delete, and a Seerr problem never undoes the removal."""
import datetime

import reclaim
from gui import view
from test_reclaim import (CONFIG, NOW, episode, history_row, make_evidence, make_libs, make_queue,
                          make_request, series_row)

SEERR = dict(CONFIG, seerr_url="http://127.0.0.1:5055", seerr_api_key="k")


def run(tmp_path, seerr_fetch, cfg=SEERR):
    later = NOW + datetime.timedelta(days=8)
    gone, calls = set(), []
    lib, movie_lib = make_libs(later, series_list=[dict(series_row(id=1, size_bytes=100), tmdbId=550)],
                               episodes_by_id={1: [episode(1, 1)]}, history_rows=[history_row(season=1, ep=1)],
                               removed_ids=gone)
    queue = make_queue(tmp_path, later)
    item = queue.flag("tv", 1, "A Show", 100, make_evidence(scanned_at=later.timestamp()))
    arr = make_request(removed_ids=gone)

    def request(url, method, headers=None, payload=None):
        calls.append(url)
        if "/api/v1/" not in url:
            arr(url, method, headers=headers)

    out = reclaim.execute(lib, movie_lib, queue, [item], cfg, request=request, seerr_fetch=seerr_fetch)
    return out, queue.items[item], calls


def test_seerr_is_cleared_after_the_delete_and_recorded(tmp_path):
    out, record, calls = run(tmp_path, lambda url, headers=None: {"mediaInfo": {"id": 7}})
    assert "/api/v3/series/1?" in calls[0]
    assert calls[1] == "http://127.0.0.1:5055/api/v1/media/7"
    assert record["seerr"] == "cleared"
    assert view.removal_message(out)[0].endswith("Cleared from Seerr.")


def test_a_seerr_outage_keeps_the_removal_and_says_so(tmp_path):
    def down(url, headers=None):
        raise OSError("refused")

    out, record, _ = run(tmp_path, down)
    assert record["state"] == "REMOVED" and out["removed"]
    text, tone = view.removal_message(out)
    assert "Not cleared in Seerr" in text and tone != "positive"


def test_without_seerr_configured_nothing_changes(tmp_path):
    out, record, calls = run(tmp_path, None, cfg=CONFIG)
    assert len(calls) == 1 and "seerr" not in record
    assert "Seerr" not in view.removal_message(out)[0]
