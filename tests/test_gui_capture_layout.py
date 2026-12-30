"""The capture harness must catch a wrapped card label and see every tab filled."""
import importlib.util
from pathlib import Path

from gui import config, demo

ROOT = Path(__file__).resolve().parents[1]


def _capture():
    spec = importlib.util.spec_from_file_location("cap", ROOT / "scripts" / "capture.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_capture_checks_wrapped_labels_and_every_popup():
    cap = _capture()
    assert "bm-posters" in cap.WRAP_JS
    names = [c[0] for c in cap.POPUP_CAPTURES]
    assert "protected-popup" in names and "history-popup" in names


def test_demo_fills_the_protected_tab(tmp_path):
    before = config.STATE_DIR
    try:
        store, _ = demo.build(str(tmp_path))
        demo.seed_protected(store)
        assert store.protected_entries()
    finally:
        config.set_state_dir(before)
