"""A demo build never writes the real data/logs folder, whoever starts it.

The fixture scans run inside demo.build() (the service-down scenario fails a
real scan on purpose), so the logs must point at the demo's temp state folder
before that first scan, not after the server starts. The conftest env vars
are removed here so the test sees what a plain `python -m gui.main --demo`
sees. The writers are replaced with recorders, so a red run cannot touch the
real files either.
"""
import os

import pytest

import actionlog
from gui import access_log, config, demo, perflog


@pytest.fixture
def recorded(monkeypatch):
    """Capture every directory the action and access writers would use."""
    for name in ("BROOMARR_ACTION_LOG_DIR", "BROOMARR_ACCESS_LOG_DIR",
                 "BROOMARR_PERF_LOG_DIR"):
        monkeypatch.delenv(name, raising=False)
    seen = {"actions": [], "access": []}

    def action_write(directory, line, max_bytes):
        seen["actions"].append((directory, line))

    def access_write(directory, line, max_bytes):
        seen["access"].append((directory, line))

    monkeypatch.setattr(actionlog, "_write", action_write)
    monkeypatch.setattr(access_log, "_write", access_write)
    monkeypatch.setattr(actionlog, "_directory", actionlog._directory)
    monkeypatch.setattr(perflog, "_directory", None, raising=False)
    monkeypatch.setattr(access_log, "_directory", None, raising=False)
    previous_state = config.STATE_DIR
    yield seen
    config.set_state_dir(previous_state)


def _real_logs():
    return os.path.join(config.REPO_ROOT, "data", "logs")


def _assert_isolated(seen):
    real = os.path.normcase(os.path.abspath(_real_logs()))
    writers = {
        "actionlog": actionlog.default_dir(),
        "perflog": perflog.default_dir(),
        "access_log": access_log.default_dir(),
    }
    for name, folder in writers.items():
        assert os.path.normcase(os.path.abspath(folder)) != real, name
    for directory, _line in seen["actions"] + seen["access"]:
        assert os.path.normcase(os.path.abspath(directory)) != real


@pytest.mark.parametrize("scenario", [None, "service-down", "watcher-mismatch"])
def test_demo_build_writes_no_action_rows_to_the_real_logs(recorded, tmp_path, scenario):
    demo.build(state_dir=str(tmp_path / "state"), scenario=scenario)
    # The scan rows must really have been written (or the test proves nothing).
    assert any(line for _dir, line in recorded["actions"]), "no scan rows seen"
    _assert_isolated(recorded)


def test_missing_config_demo_writes_no_logs_to_the_real_folder(recorded, tmp_path):
    demo.build_missing_config(state_dir=str(tmp_path / "state"))
    _assert_isolated(recorded)


def test_demo_log_folder_is_inside_its_state_folder(recorded, tmp_path):
    state = str(tmp_path / "state")
    demo.build(state_dir=state, scenario="service-down")
    expected = os.path.join(state, "logs")
    assert os.path.normcase(actionlog.default_dir()) == os.path.normcase(expected)
    assert os.path.normcase(perflog.default_dir()) == os.path.normcase(expected)
    assert os.path.normcase(access_log.default_dir()) == os.path.normcase(expected)
