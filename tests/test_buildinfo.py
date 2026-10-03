"""GUI-6: one build line shared by the CLI and the GUI footer."""
import subprocess

import broomarr
import buildinfo


def test_matches_git_log_in_a_checkout():
    out = subprocess.run(
        ["git", "log", "-1", "--format=%h %cs"], cwd=buildinfo.REPO_ROOT,
        capture_output=True, text=True).stdout.split()
    info = buildinfo.describe()
    assert (info["sha"], info["date"]) == (out[0], out[1])
    assert buildinfo.format_line(info) == "Broomarr %s %s" % (out[0], out[1])


def test_unknown_outside_a_git_checkout(tmp_path):
    info = buildinfo.describe(str(tmp_path))
    assert info["sha"] == "unknown" and info["date"] == "unknown"
    assert buildinfo.format_line(info) == "Broomarr unknown"


def test_demo_marker():
    info = {"repo": "Broomarr", "sha": "abc1234", "date": "2026-01-02"}
    assert buildinfo.format_line(info, demo=True) == \
        "Broomarr abc1234 2026-01-02 DEMO"


def test_git_missing_falls_back(monkeypatch):
    def boom(*a, **k):
        raise OSError("no git")
    monkeypatch.setattr(subprocess, "run", boom)
    assert buildinfo.describe()["sha"] == "unknown"


def test_cli_prints_the_build_line_on_start(capsys, monkeypatch):
    def stop(*a, **k):
        raise SystemExit("stop here")
    monkeypatch.setattr(broomarr, "load_config", stop)
    try:
        broomarr.main(["--all"])
    except SystemExit:
        pass
    err = capsys.readouterr().err
    assert buildinfo.format_line(buildinfo.describe()) in err
