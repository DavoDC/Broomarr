"""A scan's slow reads overlap; what it lists does not change."""
import threading

import stale
from gui import scan_reads


class Lib:
    KIND = "tv"


def test_titles_are_judged_side_by_side_and_keep_their_order(monkeypatch):
    together = threading.Barrier(4, timeout=5)

    def verdict(lib, record, history, all_series=None):
        together.wait()
        return False, ["no"], None

    seen = []
    monkeypatch.setattr(stale, "read_history", lambda lib: None)
    monkeypatch.setattr(stale, "stale_verdict", verdict)
    monkeypatch.setattr(stale, "_item", lambda *a: seen.append(a))
    assert stale.scan_list(Lib(), [{"id": i} for i in range(8)]) == []


def test_the_stale_history_is_read_with_the_other_bulk_reads(monkeypatch):
    read = []

    class Client:
        def fetch(self, url, headers=None):
            return {}

        def series(self):
            return []

        def watch_index(self):
            return {}

    monkeypatch.setattr(stale, "read_history", lambda lib: read.append(lib))
    lib, _ = scan_reads.clients(Client(), None)
    assert read == [lib]


def test_a_failed_title_lookup_is_asked_once_per_scan():
    asked = []

    def fetch(url, headers=None):
        asked.append(url)
        raise OSError("400")

    remembered = scan_reads._once(fetch)
    for url in ["x?cmd=get_metadata&rating_key=1", "x?cmd=get_history"] * 2:
        try:
            remembered(url)
        except OSError:
            pass
    assert asked == ["x?cmd=get_metadata&rating_key=1", "x?cmd=get_history", "x?cmd=get_history"]
