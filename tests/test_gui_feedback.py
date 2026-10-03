"""UI-FB (a): the in-app feedback box appends to a gitignored file Claude reads."""
import json
import urllib.error
import os

import pytest

from gui import feedback


def test_append_writes_one_json_line(tmp_path):
    path = str(tmp_path / "feedback.jsonl")
    rec = feedback.append("hold", "the grey is too dark", {"counts": {"hold": 2}},
                          now=1700000000.0, path=path)
    assert rec["tab"] == "hold" and rec["text"] == "the grey is too dark"
    assert rec["timestamp"].startswith("2023-")
    lines = open(path, encoding="utf-8").read().splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["snapshot"] == {"counts": {"hold": 2}}


def test_blank_text_rejected(tmp_path):
    with pytest.raises(ValueError):
        feedback.append("tv", "   ", {}, path=str(tmp_path / "f.jsonl"))


def test_text_and_snapshot_are_capped(tmp_path):
    path = str(tmp_path / "f.jsonl")
    rec = feedback.append("tv", "x" * 50000, {"big": "y" * 100000}, path=path)
    assert len(rec["text"]) <= feedback.MAX_TEXT
    assert rec["snapshot"] == {"truncated": True}


def test_read_recent_newest_last_and_limited(tmp_path):
    path = str(tmp_path / "f.jsonl")
    for i in range(5):
        feedback.append("tv", "note %d" % i, {}, path=path)
    got = feedback.read_recent(limit=2, path=path)
    assert [r["text"] for r in got] == ["note 3", "note 4"]


def test_read_recent_missing_file_is_empty(tmp_path):
    assert feedback.read_recent(path=str(tmp_path / "none.jsonl")) == []


def test_read_skips_a_corrupt_line(tmp_path):
    path = str(tmp_path / "f.jsonl")
    feedback.append("tv", "ok", {}, path=path)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write("{not json\n")
    assert len(feedback.read_recent(path=path)) == 1


def test_default_path_is_under_data_and_gitignored():
    assert feedback.default_path().replace("\\", "/").endswith(
        "data/feedback/feedback.jsonl")
    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    assert "data/" in open(os.path.join(repo, ".gitignore")).read()


def test_env_override(tmp_path, monkeypatch):
    monkeypatch.setenv("BROOMARR_FEEDBACK_DIR", str(tmp_path))
    assert feedback.default_path() == str(tmp_path / "feedback.jsonl")


def test_routes_roundtrip(tmp_path):
    pytest.importorskip("nicegui")
    import urllib.request
    from gui_server import demo_server, get
    with demo_server(str(tmp_path / "s.log"),
                     extra_env={"BROOMARR_FEEDBACK_DIR": str(tmp_path)}) as port:
        req = urllib.request.Request(
            "http://127.0.0.1:%d/feedback.json" % port,
            data=json.dumps({"tab": "tv", "text": "dense rows please"}).encode(),
            headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=10) as r:
            assert r.status == 200
        code, body = get(port, "/feedback.json")
        recs = json.loads(body)["feedback"]
        assert code == 200 and recs[-1]["text"] == "dense rows please"
        assert recs[-1]["snapshot"]["status"]["counts"]
        bad = urllib.request.Request(
            "http://127.0.0.1:%d/feedback.json" % port,
            data=b'{"tab":"tv","text":""}',
            headers={"Content-Type": "application/json"}, method="POST")
        with pytest.raises(urllib.error.HTTPError) as exc:
            urllib.request.urlopen(bad, timeout=10)
        assert exc.value.code == 400
    assert (tmp_path / "feedback.jsonl").exists()


def test_every_tab_page_has_the_feedback_control(tmp_path):
    pytest.importorskip("nicegui")
    from gui_server import demo_server, get
    with demo_server(str(tmp_path / "s.log")) as port:
        for tab in ("dashboard", "tv", "movies", "blocked", "hold",
                    "history", "howto"):
            code, body = get(port, "/?tab=%s" % tab)
            assert code == 200 and "feedback-open" in body, tab
