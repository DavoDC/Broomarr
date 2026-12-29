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
    buildinfo.clear_cache()
    assert buildinfo.describe()["sha"] == "unknown"
    buildinfo.clear_cache()


def test_git_runs_once_per_ttl_and_never_opens_a_console(monkeypatch):
    """/status.json is polled every 2 s per open tab; under pythonw each
    git spawn without CREATE_NO_WINDOW flashed a console window."""
    calls = []

    def fake(argv, **kw):
        calls.append(kw)
        return subprocess.CompletedProcess(argv, 0, "abc1234 2026-01-02", "")
    monkeypatch.setattr(subprocess, "run", fake)
    buildinfo.clear_cache()
    for _ in range(50):
        assert buildinfo.describe()["sha"] == "abc1234"
    buildinfo.clear_cache()
    assert len(calls) == 2  # one log + one status, once per TTL
    if hasattr(subprocess, "CREATE_NO_WINDOW"):
        assert all(c["creationflags"] & subprocess.CREATE_NO_WINDOW
                   for c in calls)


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
