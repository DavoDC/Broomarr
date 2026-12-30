"""Perf log: one JSON line per timed action in perf.jsonl. Stdlib only,
never records titles or names, never raises, rotates past 1 MB."""
import json
import os

import pytest

from gui import perflog


def _rows(folder):
    path = os.path.join(str(folder), "perf.jsonl")
    with open(path, encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def test_record_writes_one_line_with_fixed_keys(tmp_path):
    perflog.record("tab-build", 12.345, 450, directory=str(tmp_path))
    rows = _rows(tmp_path)
    assert len(rows) == 1
    assert set(rows[0]) == {"time", "sha", "action", "ms", "items"}
    assert rows[0]["action"] == "tab-build"
    assert rows[0]["ms"] == 12.3
    assert rows[0]["items"] == 450


def test_timed_block_records_elapsed_ms(tmp_path):
    with perflog.timed("scan", items=3, directory=str(tmp_path)):
        pass
    rows = _rows(tmp_path)
    assert rows[0]["action"] == "scan"
    assert rows[0]["ms"] >= 0
    assert rows[0]["items"] == 3


def test_timed_still_logs_and_propagates_an_error(tmp_path):
    with pytest.raises(ValueError):
        with perflog.timed("popup-build", directory=str(tmp_path)):
            raise ValueError("boom")
    assert _rows(tmp_path)[0]["action"] == "popup-build"


def test_rotates_past_one_megabyte(tmp_path):
    path = os.path.join(str(tmp_path), "perf.jsonl")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("x" * (perflog.MAX_BYTES + 10))
    perflog.record("render-rows", 2.0, 5, directory=str(tmp_path))
    assert os.path.getsize(path) < 1000
    assert os.path.exists(path + ".1")


def test_never_raises_when_the_folder_cannot_be_used(tmp_path):
    blocker = tmp_path / "not-a-folder"
    blocker.write_text("x", encoding="utf-8")
    assert perflog.record("scan", 1.0, 1, directory=str(blocker)) is None


def test_default_dir_honours_the_env_override(monkeypatch, tmp_path):
    monkeypatch.setenv("BROOMARR_PERF_LOG_DIR", str(tmp_path))
    assert perflog.default_dir() == str(tmp_path)
