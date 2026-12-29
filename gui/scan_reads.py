"""Faster reads for one GUI scan: each URL is fetched once and the slow bulk
reads overlap. It works on throwaway copies of the clients, so the ones the
delete path re-verifies through never see a remembered answer.
"""
import copy
import threading
from concurrent.futures import ThreadPoolExecutor


def _once(fetch):
    answers, locks, guard = {}, {}, threading.Lock()

    def remembered(url, headers=None):
        with guard:
            lock = locks.setdefault(url, threading.Lock())
        with lock:
            if url not in answers:
                answers[url] = fetch(url, headers)
            return answers[url]

    return remembered


def clients(lib, movie_lib):
    """(lib, movie_lib) copies for one scan, with the bulk reads already in.
    A failed read raises here exactly as it would inside the scan."""
    lib = copy.copy(lib)
    lib.fetch = _once(lib.fetch)
    reads = [lib.series, lib.watch_index]
    if movie_lib is not None:
        movie_lib = copy.copy(movie_lib)
        movie_lib.fetch = _once(movie_lib.fetch)
        movie_lib.refresh()  # a Scan must refetch Radarr
        reads += [movie_lib.movies, movie_lib.movie_watch_index]
    with ThreadPoolExecutor(len(reads)) as pool:
        for future in [pool.submit(read) for read in reads]:
            future.result()
    return lib, movie_lib
