"""GUI-16: importing gui.data or gui.main first works in a fresh
interpreter (no conftest sys.path help), and gui/main.py's docstring names
a run command that works."""
import os
import subprocess
import sys

import pytest

pytest.importorskip("nicegui")

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.mark.parametrize("module", ["gui.data", "gui.main"])
def test_module_imports_first_in_a_fresh_interpreter(module):
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    done = subprocess.run(
        [sys.executable, "-c", "import %s" % module], cwd=REPO, env=env,
        capture_output=True, text=True, timeout=60,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert done.returncode == 0, done.stderr


def test_main_docstring_names_the_working_run_command():
    with open(os.path.join(REPO, "gui", "main.py"), encoding="utf-8") as fh:
        head = fh.read(600)
    assert "python -m gui.main" in head
    assert "python gui/main.py" not in head
