"""Rails: capture runs side by side, verify rejects a run whose code changed
under it, and demo mode never writes the real health file."""
import importlib.util
import os
import threading

from gui import config

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _script(name):
    spec = importlib.util.spec_from_file_location(
        name + "_rails", os.path.join(REPO, "scripts", name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_capture_shards_run_at_the_same_time_and_keep_their_order():
    capture = _script("capture")
    together = threading.Barrier(4, timeout=10)

    def shard(scenario, part):
        together.wait()  # breaks, and fails, if the shards are serial
        return {"%s-%s" % (scenario, part): []}

    done = capture.run_shards(["a", "b"], ["tabs", "popups"], shard)
    assert [list(r) for _, r in done] == [["a-tabs"], ["a-popups"],
                                          ["b-tabs"], ["b-popups"]]


def test_verify_sees_a_file_edited_during_the_run(tmp_path):
    verify = _script("verify")
    (tmp_path / "gui").mkdir()
    path = tmp_path / "gui" / "a.py"
    path.write_text("1", encoding="utf-8")
    before = verify.fingerprint(str(tmp_path))
    assert verify.fingerprint(str(tmp_path)) == before
    os.utime(path, (1, 1))
    assert verify.fingerprint(str(tmp_path)) != before


def test_the_health_file_follows_the_state_dir_and_comes_back(tmp_path):
    real = config.HEALTH_PATH
    previous = config.set_state_dir(str(tmp_path))
    try:
        assert os.path.dirname(config.HEALTH_PATH) == str(tmp_path)
    finally:
        config.set_state_dir(previous)
    assert config.HEALTH_PATH == real
