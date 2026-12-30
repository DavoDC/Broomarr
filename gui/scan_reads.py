"""Faster reads for one GUI scan: each URL is fetched once and the slow bulk
reads overlap. It works on throwaway copies of the clients, so the ones the
delete path re-verifies through never see a remembered answer.
"""
import contextlib
import copy
import threading
from concurrent.futures import ThreadPoolExecutor

import stale


def _once(fetch):
    answers, failed, locks, guard = {}, {}, {}, threading.Lock()

    def remembered(url, headers=None):
        with guard:
            lock = locks.setdefault(url, threading.Lock())
        with lock:
            if url in failed:
                raise failed[url]
            if url not in answers:
                try:
                    answers[url] = fetch(url, headers)
                except Exception as exc:
                    # A title lookup that fails keeps failing; asking again for
                    # every title that wants it took most of the scan.
                    if "cmd=get_metadata" in url:
                        failed[url] = exc
                    raise
            return answers[url]

    return remembered


def clients(lib, movie_lib):
    """(lib, movie_lib) copies for one scan, with the bulk reads already in.
    A failed read raises here exactly as it would inside the scan."""
    lib = copy.copy(lib)
    lib.fetch = _once(lib.fetch)
    def history(client):
        def read():
            # Only warms the answer: the stale list reports its own failure.
            with contextlib.suppress(Exception):
                stale.read_history(client)
        return read

    reads = [lib.series, lib.watch_index, history(lib)]
    if movie_lib is not None:
        movie_lib = copy.copy(movie_lib)
        movie_lib.fetch = _once(movie_lib.fetch)
        movie_lib.refresh()  # a Scan must refetch Radarr
        reads += [movie_lib.movies, movie_lib.movie_watch_index,
                  history(movie_lib)]
    with ThreadPoolExecutor(len(reads)) as pool:
        for future in [pool.submit(read) for read in reads]:
            future.result()
    return lib, movie_lib
