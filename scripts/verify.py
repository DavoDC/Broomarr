"""One command that says whether the repo is healthy (WS-084).

    python scripts/verify.py            unit tests, ui_check, headless capture
    python scripts/verify.py --fast     unit tests only (no browser)

Prints one line per step with its seconds and a final line that is exactly
`PASS` or `FAIL <first failing step>`; exit 0 on PASS. Standard library only.
Read only: it starts throwaway demo servers on free ports and never touches
the live GUI or any real service.
"""
import argparse
import importlib.util
import os
import subprocess
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "src"))
import build  # noqa: E402
PY = sys.executable


def _xdist_installed():
    return importlib.util.find_spec("xdist") is not None


QUICK_SCENARIOS = "default,service-down"


def steps(fast, has_xdist=None, full=False):
    """Tests run in parallel (about 3x faster) when pytest-xdist is present."""
    if has_xdist is None:
        has_xdist = _xdist_installed()
    pytest_argv = [PY, "-m", "pytest", "tests", "-q", "-x"]
    if has_xdist:
        pytest_argv += ["-n", "4"]
    plan = [("tests", pytest_argv)]
    if not fast:
        plan.append(("ui_check", [PY, "-m", "gui.ui_check"]))
        capture = [PY, os.path.join("scripts", "capture.py"),
                   "--widths", "1280,390"]
        if not full:
            capture += ["--scenarios", QUICK_SCENARIOS]
        plan.append(("capture", capture))
    return plan


def run(plan, runner=subprocess.run, clock=time.monotonic, out=sys.stdout):
    """Run each step; returns (ok, name of the first failing step or None)."""
    first_bad = None
    total = clock()
    for name, argv in plan:
        began = clock()
        done = runner(argv, cwd=REPO, capture_output=True, text=True)
        took = clock() - began
        ok = done.returncode == 0
        out.write("%-9s %s  %.1fs\n" % (name, "ok" if ok else "FAILED", took))
        if not ok:
            tail = (done.stdout + done.stderr).strip().splitlines()[-12:]
            out.write("\n".join("    " + line for line in tail) + "\n")
            first_bad = first_bad or name
            break
    out.write("total     %.1fs\n" % (clock() - total))
    out.write("PASS\n" if first_bad is None else "FAIL %s\n" % first_bad)
    return first_bad is None, first_bad


def fingerprint(repo=REPO):
    """Modified times of the code a run tests, to spot an edit under it."""
    seen = {}
    for top in ("src", "gui", "scripts", "tests"):
        for root, _, files in os.walk(os.path.join(repo, top)):
            for name in files:
                if name.endswith(".py"):
                    path = os.path.join(root, name)
                    seen[path] = os.path.getmtime(path)
    return seen


def log_timing(seconds, verdict, path=os.path.join(REPO, "data", "logs", "verify-times.log")):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as handle:
        handle.write("%s %s %.1fs %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), build.STAMP,
                                           seconds, verdict))


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python scripts/verify.py")
    parser.add_argument("--fast", action="store_true",
                        help="unit tests only, no browser")
    parser.add_argument("--full", action="store_true",
                        help="capture every demo scenario (slow, several minutes)")
    args = parser.parse_args(argv)
    before, began = fingerprint(), time.monotonic()
    ok, first_bad = run(steps(args.fast, full=args.full))
    if fingerprint() != before:
        ok, first_bad = False, "code was edited during the run, run it again"
        print("FAIL %s" % first_bad)
    log_timing(time.monotonic() - began, "PASS" if ok else "FAIL %s" % first_bad)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
