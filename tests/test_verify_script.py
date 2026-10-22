"""WS-084: scripts/verify.py ends in exactly PASS or FAIL <step>."""
import io
import os
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "scripts"))
import verify  # noqa: E402


def fake_runner(codes):
    seq = iter(codes)

    def runner(argv, **kw):
        return types.SimpleNamespace(returncode=next(seq), stdout="o\n",
                                     stderr="e\n")
    return runner


def test_all_green_ends_in_pass():
    out = io.StringIO()
    ok, bad = verify.run(verify.steps(False), runner=fake_runner([0, 0, 0]),
                         out=out)
    assert ok and bad is None
    assert out.getvalue().splitlines()[-1] == "PASS"
    assert "ui_check" in out.getvalue() and "capture" in out.getvalue()


def test_first_failure_stops_and_is_named():
    out = io.StringIO()
    ok, bad = verify.run(verify.steps(False), runner=fake_runner([0, 1]),
                         out=out)
    assert not ok and bad == "ui_check"
    assert out.getvalue().splitlines()[-1] == "FAIL ui_check"
    assert "capture" not in out.getvalue().replace("FAIL", "")


def test_tests_step_runs_parallel_only_when_xdist_is_installed():
    with_x = dict(verify.steps(True, has_xdist=True))["tests"]
    without = dict(verify.steps(True, has_xdist=False))["tests"]
    assert "-n" in with_x and "-n" not in without


def test_capture_is_quick_by_default_and_full_on_request():
    quick = dict(verify.steps(False))["capture"]
    full = dict(verify.steps(False, full=True))["capture"]
    assert "--scenarios" in quick and "--scenarios" not in full


def test_fast_skips_the_browser_steps():
    assert [n for n, _ in verify.steps(True)] == ["tests"]
