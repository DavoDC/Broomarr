"""A scan reads the tag list once; anything outside a scan reads it fresh."""
import threading

import broomarr


class Lib(broomarr._ServiceClient):
    def __init__(self):
        super().__init__({"watcher": "w", "quiet_days": 14})
        self.reads = 0

    def _read_tags(self):
        self.reads += 1
        return [{"id": 1, "label": "keep"}]


def test_inside_a_scan_tags_are_read_once():
    lib = Lib()
    with lib.tags_cached():
        for _ in range(3):
            assert lib.keep_reason({"tags": [1]})
            lib.is_parents_tagged({"tags": [1]})
    assert lib.reads == 1


def test_outside_a_scan_every_check_reads_fresh():
    lib = Lib()
    with lib.tags_cached():
        lib.keep_reason({"tags": [1]})
    lib.keep_reason({"tags": [1]})
    lib.keep_reason({"tags": [1]})
    assert lib.reads == 3


def test_another_thread_never_sees_the_scan_cache():
    """A Remove pressed while a scan runs must still re-read the tags."""
    lib = Lib()
    with lib.tags_cached():
        lib.keep_reason({"tags": [1]})
        other = threading.Thread(target=lib.keep_reason, args=({"tags": [1]},))
        other.start()
        other.join()
    assert lib.reads == 2
