"""Name the person behind removals made with login off.

    python scripts/set_local_name.py NAME

History then shows NAME instead of "local". Only the gitignored config file
changes, so the name never enters the repo."""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

import actionlog  # noqa: E402
import broomarr  # noqa: E402


def apply(path, name):
    with open(path, encoding="utf-8") as fh:
        raw = json.load(fh)
    raw["local_user_name"] = name
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(raw, fh, indent=2)
        fh.write("\n")


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print(__doc__)
        return 2
    apply(broomarr.CONFIG, args[0])
    print("set local_user_name")
    # The name itself is never logged: only the fact that it changed.
    actionlog.log("set_local_name", "ok", actionlog.os_user(),
                  field="local_user_name")
    return 0


if __name__ == "__main__":
    sys.exit(main())
