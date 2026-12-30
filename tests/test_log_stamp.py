"""Every log says when it was written and which code wrote it."""
import io
import json
import re

import build
from gui import access_log, logstamp, perflog


def test_perf_and_access_rows_carry_the_build(tmp_path):
    perflog.record("scan", 1, directory=str(tmp_path))
    row = json.loads((tmp_path / "perf.jsonl").read_text(encoding="utf-8"))
    assert row["sha"] == build.STAMP
    access_log.AccessLogMiddleware(None, directory=str(tmp_path))._record({}, 200)
    row = json.loads((tmp_path / "access.jsonl").read_text(encoding="utf-8"))
    assert row["sha"] == build.STAMP and row["time"]


def test_server_output_gets_time_and_build_once_per_line():
    raw = io.StringIO()
    out = logstamp.Stamped(raw)
    out.write("one\ntw")
    out.write("o\n")
    lines = raw.getvalue().splitlines()
    assert [line.split(" ", 2)[2] for line in lines] == ["one", "two"]
    assert re.match(r"\S+ %s " % re.escape(build.STAMP), lines[0])
    assert out.isatty() is False
