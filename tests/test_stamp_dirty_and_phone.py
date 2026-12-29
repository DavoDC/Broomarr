"""The stamp marks uncommitted changes, and sits last on a phone."""
import os
import sys
import subprocess
from pathlib import Path

from src import buildinfo

ROOT = Path(__file__).resolve().parent.parent


def _git(cwd, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com",
                    *args], cwd=cwd, check=True, capture_output=True)


def test_uncommitted_change_is_marked_dirty(tmp_path):
    _git(tmp_path, "init", "-q")
    (tmp_path / "a.txt").write_text("1")
    _git(tmp_path, "add", "a.txt")
    _git(tmp_path, "commit", "-qm", "a")
    buildinfo.clear_cache()
    assert buildinfo.describe(str(tmp_path))["dirty"] is False
    (tmp_path / "a.txt").write_text("2")
    buildinfo.clear_cache()
    assert buildinfo.describe(str(tmp_path))["dirty"] is True


def test_phone_stamp_is_ordered_after_the_page():
    css = (ROOT / "gui" / "chrome.py").read_text(encoding="utf-8")
    assert 'text-align:left;order:99;' in css


def test_capture_check_accepts_the_dirty_marker():
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
    import capture
    html = '<div data-testid="build-footer">abc1234+dirty 7:59pm DEMO</div>'
    assert capture.BUILD_RE.search(html)
