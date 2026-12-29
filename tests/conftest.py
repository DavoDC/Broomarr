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
