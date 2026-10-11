"""One command that says whether the repo is healthy (WS-084).

    python scripts/verify.py            unit tests, ui_check, headless capture
    python scripts/verify.py --fast     unit tests only (no browser)

Prints one line per step with its seconds and a final line that is exactly
`PASS` or `FAIL <first failing step>`; exit 0 on PASS. Standard library only.
Read only: it starts throwaway demo servers on free ports and never touches
the live GUI or any real service.
"""
import argparse
import os
import subprocess
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable


def steps(fast):
    plan = [("tests", [PY, "-m", "pytest", "tests", "-q", "-x"])]
    if not fast:
        plan.append(("ui_check", [PY, "-m", "gui.ui_check"]))
        plan.append(("capture", [PY, os.path.join("scripts", "capture.py"),
                                 "--widths", "1280,390"]))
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


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python scripts/verify.py")
    parser.add_argument("--fast", action="store_true",
                        help="unit tests only, no browser")
    args = parser.parse_args(argv)
    ok, _ = run(steps(args.fast))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
