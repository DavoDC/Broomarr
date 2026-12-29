"""A plain pytest run must not fall back to serial."""
import os

import pytest


def test_plain_run_uses_workers(request):
    pytest.importorskip("xdist")
    if request.config.getoption("numprocesses", None) == 0:
        pytest.skip("serial run asked for")
    assert os.environ.get("PYTEST_XDIST_WORKER")
