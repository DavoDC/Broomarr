"""In-app feedback capture: one JSON line per note, appended to a
gitignored file so an agent (or a person) can read what was said about
which tab, together with the state the page was in. No NiceGUI import, no
safety logic, no network.
"""
import datetime
import json
import os

from gui import config

MAX_TEXT = 4000
MAX_SNAPSHOT_BYTES = 16000
FILE_NAME = "feedback.jsonl"


def default_path():
    """data/feedback/feedback.jsonl (data/ is gitignored); the
    BROOMARR_FEEDBACK_DIR variable redirects it, which tests rely on."""
    folder = (os.environ.get("BROOMARR_FEEDBACK_DIR")
              or os.path.join(config.REPO_ROOT, "data", "feedback"))
    return os.path.join(folder, FILE_NAME)


def append(tab, text, snapshot, now=None, path=None):
    text = (text or "").strip()
    if not text:
        raise ValueError("feedback text is empty")
    snapshot = snapshot if isinstance(snapshot, dict) else {}
    if len(json.dumps(snapshot, default=str)) > MAX_SNAPSHOT_BYTES:
        snapshot = {"truncated": True}
    moment = (datetime.datetime.fromtimestamp(now) if now is not None
              else datetime.datetime.now())
    record = {"timestamp": moment.isoformat(timespec="seconds"),
              "tab": str(tab or "")[:40], "text": text[:MAX_TEXT],
              "snapshot": snapshot}
    path = path or default_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, default=str) + "\n")
    return record


def read_recent(limit=50, path=None):
    """Newest last. A missing file is empty; a corrupt line is skipped."""
    path = path or default_path()
    try:
        with open(path, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except OSError:
        return []
    records = []
    for line in lines:
        try:
            records.append(json.loads(line))
        except ValueError:
            continue
    return records[-limit:] if limit else records
