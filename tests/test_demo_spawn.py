import subprocess
import sys
import time

import pytest

from gui import demo


def test_spawn_raises_after_timeout_when_server_prints_nothing(monkeypatch):
    real = subprocess.Popen

    def silent(argv, **kwargs):
        return real([sys.executable, "-c", "import time; time.sleep(30)"], **kwargs)

    monkeypatch.setattr(demo.subprocess, "Popen", silent)
    start = time.monotonic()
    with pytest.raises(OSError):
        demo.spawn(timeout=1)
    assert time.monotonic() - start < 10
