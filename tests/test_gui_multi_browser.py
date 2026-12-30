"""Select, review, confirm and read the result in headless Chrome. It starts
its own --demo server, so the red button only ever deletes demo data."""
import importlib.util
import os

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _capture():
    spec = importlib.util.spec_from_file_location(
        "capture", os.path.join(REPO, "scripts", "capture.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_confirm_all_removes_and_shows_the_result(tmp_path):
    cap = _capture()
    chrome = cap.find_chrome()
    if not chrome:
        pytest.skip("no Chrome")
    click = "document.querySelector('[data-testid%s]').click()"
    server = cap.DemoServer("default")
    try:
        browser = cap.Browser(chrome)
        try:
            dom, console = browser.visit(
                server.base + "/?tab=tv", tmp_path / "result.png", 1280,
                steps=(click % '="select-tv"', click % '^="row-tv-"',
                       click % '="review-removal"',
                       click % '="batch-remove"'))
        finally:
            browser.close()
    finally:
        server.stop()
    assert "Removed 1 of 1" in dom, console
    assert "Gone from disk" in dom or "Not confirmed" in dom
