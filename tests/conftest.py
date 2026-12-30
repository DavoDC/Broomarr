import os
import shutil
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))


@pytest.fixture(autouse=True, scope="session")
def _protected_list_to_temp():
    """Tests never read or write the real data/protected.json: demo and
    test cfgs set protected_file, and this covers every cfg that does not."""
    import protect

    folder = tempfile.mkdtemp(prefix="broomarr-protected-")
    previous = protect.DEFAULT_PATH
    protect.DEFAULT_PATH = os.path.join(folder, "protected.json")
    yield
    protect.DEFAULT_PATH = previous
    shutil.rmtree(folder, ignore_errors=True)


@pytest.fixture(autouse=True, scope="session")
def _access_log_to_temp():
    """Tests never write the real data/logs/access.jsonl. The env var is
    inherited by subprocess servers the tests start as well."""
    folder = tempfile.mkdtemp(prefix="broomarr-access-")
    previous = os.environ.get("BROOMARR_ACCESS_LOG_DIR")
    os.environ["BROOMARR_ACCESS_LOG_DIR"] = folder
    yield folder
    if previous is None:
        os.environ.pop("BROOMARR_ACCESS_LOG_DIR", None)
    else:
        os.environ["BROOMARR_ACCESS_LOG_DIR"] = previous
    shutil.rmtree(folder, ignore_errors=True)


@pytest.fixture(autouse=True, scope="session")
def _action_log_to_temp():
    """Tests never write the real data/logs/actions.log. The env var is
    inherited by subprocess servers the tests start as well."""
    folder = tempfile.mkdtemp(prefix="broomarr-actions-")
    previous = os.environ.get("BROOMARR_ACTION_LOG_DIR")
    os.environ["BROOMARR_ACTION_LOG_DIR"] = folder
    yield folder
    if previous is None:
        os.environ.pop("BROOMARR_ACTION_LOG_DIR", None)
    else:
        os.environ["BROOMARR_ACTION_LOG_DIR"] = previous
    shutil.rmtree(folder, ignore_errors=True)


@pytest.hookimpl(tryfirst=True)
def pytest_cmdline_main(config):
    """A plain `pytest` runs on 4 workers when pytest-xdist is installed
    (about 4x faster). `-n 0` still forces a serial run."""
    if (config.pluginmanager.hasplugin("xdist")
            and config.option.numprocesses is None
            and not hasattr(config, "workerinput")
            and not config.option.usepdb):
        config.option.numprocesses = 4
