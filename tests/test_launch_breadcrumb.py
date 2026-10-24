"""run-gui.bat writes one launch breadcrumb line before Python starts.

The bat cds to the folder above its own location, so it is copied into a tmp tree
with no `gui` package. The copy has no `gui` package, so the windowless start fails with a non-zero code
at once, and nothing in the copy can start the real GUI.
"""
import re
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BAT = ROOT / "scripts" / "run-gui.bat"
LINE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} launch args=--no-pause$")


def _run_copy(tmp_path: Path, *args: str) -> subprocess.CompletedProcess:
    scripts = tmp_path / "scripts"
    scripts.mkdir(exist_ok=True)
    shutil.copyfile(BAT, scripts / "run-gui.bat")
    return subprocess.run(
        ["cmd", "/c", str(scripts / "run-gui.bat"), *args],
        cwd=tmp_path, capture_output=True, text=True, timeout=60,
    )


def test_each_launch_appends_one_breadcrumb_line(tmp_path):
    for _ in range(2):
        _run_copy(tmp_path, "--no-pause")
    log = tmp_path / "data" / "logs" / "launch-breadcrumb.log"
    lines = log.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2, lines
    assert all(LINE.match(ln) for ln in lines), lines


def test_failed_breadcrumb_write_does_not_fail_the_launch(tmp_path):
    (tmp_path / "data").write_text("a file, so data\\logs cannot be created", encoding="utf-8")
    result = _run_copy(tmp_path, "--no-pause")
    assert result.returncode != 0, (result.returncode, result.stdout, result.stderr)
    assert "cannot find the path" not in (result.stdout + result.stderr).lower()
