"""A scan reads each service URL once, and overlaps the slow reads."""
import threading
import time

from gui import demo


def _store(tmp_path):
    return demo.build(state_dir=str(tmp_path))[0]


def _spy(store, delay=0.0):
    seen, live, peak, lock = [], [0], [0], threading.Lock()
    real = store.lib.fetch

    def fetch(url, headers=None):
        with lock:
            seen.append(url)
            live[0] += 1
            peak[0] = max(peak[0], live[0])
        time.sleep(delay)
        try:
            return real(url, headers)
        finally:
            with lock:
                live[0] -= 1

    store.lib.fetch = store.movie_lib.fetch = fetch
    return seen, peak, fetch


def test_scan_reads_each_url_once(tmp_path):
    store = _store(tmp_path)
    seen, _, _ = _spy(store)
    store.run_scan()
    assert sorted(seen) == sorted(set(seen))


def test_scan_overlaps_the_bulk_reads(tmp_path):
    store = _store(tmp_path)
    _, peak, _ = _spy(store, delay=0.02)
    store.run_scan()
    assert peak[0] >= 3


def test_scan_leaves_the_shared_clients_reading_fresh(tmp_path):
    """The delete path re-verifies through these clients: no memo on them."""
    store = _store(tmp_path)
    seen, _, fetch = _spy(store)
    store.run_scan()
    assert store.lib.fetch is fetch and store.movie_lib.fetch is fetch
    del seen[:]
    store.lib.series()
    store.lib.series()
    assert len(seen) == 2


def test_duplicate_keys_are_built_once_per_movie_list(tmp_path):
    lib = _store(tmp_path).movie_lib
    first = lib._duplicate_keys()
    assert lib._duplicate_keys() is first
    lib.refresh()
    assert lib._duplicate_keys() is not first
