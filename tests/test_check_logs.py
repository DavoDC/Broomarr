"""scripts/check_logs.py: finds failed actions, tracebacks and Seerr gaps in the app's logs.

Fixture logs only: every test writes its own actions.log and gui_*.log into
tmp_path and passes --logs-dir, so the real data/logs folder is never read.
"""
import importlib.util
import json
import os

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location(
    "check_logs", os.path.join(REPO, "scripts", "check_logs.py"))
check_logs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_logs)

T1 = "2026-12-30T10:00:00+08:00"
T2 = "2026-12-30T11:00:00+08:00"
T3 = "2026-12-30T12:00:00+08:00"
T4 = "2026-12-30T13:00:00+08:00"


def row(time, action, outcome, **details):
    return {"time": time, "action": action, "outcome": outcome,
            "actor": "someone", "ip": "192.0.2.7", "details": details}


def write_actions(folder, rows, raw_lines=()):
    lines = [json.dumps(r) for r in rows] + list(raw_lines)
    (folder / "actions.log").write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_gui(folder, name, lines):
    (folder / name).write_text("\n".join(lines) + "\n", encoding="utf-8")


def run(folder, capsys, *extra):
    code = check_logs.main(["--logs-dir", str(folder), *extra])
    out = capsys.readouterr().out
    return code, out


def test_clean_logs_exit_zero(tmp_path, capsys):
    write_actions(tmp_path, [row(T1, "scan", "start"), row(T2, "scan", "ok")])
    write_gui(tmp_path, "gui_1.log", ["plain startup line"])
    code, out = run(tmp_path, capsys)
    assert code == 0
    assert "0 failed actions" in out
    assert "0 tracebacks" in out


def test_failed_outcome_is_found_by_outcome_not_title(tmp_path, capsys):
    write_actions(tmp_path, [
        row(T1, "scan", "ok", title="a failed attempt"),
        row(T2, "flag", "failed", title="Nothing Special", reason="disk full"),
        row(T3, "cancel", "refused", title="x"),
    ])
    code, out = run(tmp_path, capsys)
    assert code == 1
    assert "1 failed action" in out
    assert "disk full" in out
    assert "refused" not in out


def test_tracebacks_grouped_by_final_exception_line(tmp_path, capsys):
    write_gui(tmp_path, "gui_1.log", [
        f"{T1} abc123 Traceback (most recent call last):",
        f"{T1} abc123   File \"x.py\", line 3, in press",
        f"{T1} abc123     return SERVICE[kind]",
        f"{T1} abc123 TypeError: tuple indices must be integers",
        f"{T3} abc123 Traceback (most recent call last):",
        f"{T3} abc123   File \"x.py\", line 3, in press",
        f"{T3} abc123 TypeError: tuple indices must be integers",
        f"{T2} abc123 Traceback (most recent call last):",
        f"{T2} abc123 KeyError: 'x'",
    ])
    code, out = run(tmp_path, capsys)
    assert code == 1
    assert "3 tracebacks" in out
    assert "2  TypeError: tuple indices must be integers" in out
    assert f"first {T1}" in out and f"last {T3}" in out
    assert "1  KeyError: 'x'" in out


def test_unprefixed_gui_traceback_is_counted(tmp_path, capsys):
    write_gui(tmp_path, "gui_52381.log", [
        "Traceback (most recent call last):",
        '  File "gui/main.py", line 9, in run',
        "    raise RuntimeError('parent deleted')",
        "RuntimeError: The parent element has been deleted.",
    ])
    code, out = run(tmp_path, capsys)
    assert code == 1
    assert "1  RuntimeError: The parent element has been deleted." in out


def test_chained_exception_is_one_traceback_grouped_by_last_line(tmp_path, capsys):
    write_gui(tmp_path, "gui_1.log", [
        f"{T1} abc Traceback (most recent call last):",
        f"{T1} abc   File \"a.py\", line 1, in f",
        f"{T1} abc     open(p)",
        f"{T1} abc FileNotFoundError: first",
        f"{T1} abc ",
        f"{T1} abc During handling of the above exception, another exception occurred:",
        f"{T1} abc ",
        f"{T1} abc Traceback (most recent call last):",
        f"{T1} abc   File \"b.py\", line 2, in g",
        f"{T1} abc PermissionError: [WinError 5] Access is denied",
    ])
    code, out = run(tmp_path, capsys)
    assert "1 traceback" in out
    assert "1  PermissionError: [WinError 5] Access is denied" in out
    assert "earlier in chain: FileNotFoundError: first" in out


def test_chain_line_repeating_the_final_line_is_not_listed_twice(tmp_path, capsys):
    write_gui(tmp_path, "gui_1.log", [
        f"{T1} abc Traceback (most recent call last):",
        f"{T1} abc RuntimeError: slot deleted",
        f"{T1} abc ",
        f"{T1} abc During handling of the above exception, another exception occurred:",
        f"{T1} abc Traceback (most recent call last):",
        f"{T1} abc RuntimeError: slot deleted",
    ])
    code, out = run(tmp_path, capsys)
    assert "1  RuntimeError: slot deleted" in out
    assert "earlier in chain" not in out


def test_since_drops_older_rows_and_tracebacks(tmp_path, capsys):
    write_actions(tmp_path, [row(T1, "scan", "failed", reason="old"),
                             row(T3, "scan", "failed", reason="new")])
    write_gui(tmp_path, "gui_1.log", [
        f"{T1} abc Traceback (most recent call last):",
        f"{T1} abc ValueError: old",
        f"{T4} abc Traceback (most recent call last):",
        f"{T4} abc ValueError: new",
    ])
    code, out = run(tmp_path, capsys, "--since", T2)
    assert code == 1
    assert "1 failed action" in out
    assert "new" in out and "old" not in out
    assert "1  ValueError: new" in out


def test_remove_ok_without_seerr_row_is_flagged(tmp_path, capsys):
    write_actions(tmp_path, [
        row(T1, "seerr-clear", "ok", kind="movie", service_id=5, title="A"),
        row(T2, "remove", "ok", kind="tv", service_id=9, title="B", result="removed"),
        row(T3, "remove", "ok", kind="movie", service_id=5, title="A", result="removed"),
        row(T4, "seerr-clear", "ok", kind="movie", service_id=5, title="A", result="cleared"),
    ])
    code, out = run(tmp_path, capsys)
    assert code == 1
    assert "1 removal without a Seerr row" in out
    assert "service id 9" in out


def test_remove_ok_with_following_seerr_row_is_clean(tmp_path, capsys):
    write_actions(tmp_path, [
        row(T1, "seerr-clear", "ok", kind="movie", service_id=1, title="A"),
        row(T2, "remove", "ok", kind="movie", service_id=2, title="B", result="removed"),
        row(T2, "seerr-clear", "failed", kind="movie", service_id=2, title="B", error="x"),
    ])
    code, out = run(tmp_path, capsys)
    assert "0 removals without a Seerr row" in out
    assert "1 failed action" in out  # the seerr-clear failure itself is reported


def test_batch_summary_remove_row_is_not_a_title_removal(tmp_path, capsys):
    # gui/data.py writes this batch row: kind, items, removed, and no result or service id.
    write_actions(tmp_path, [
        row(T1, "seerr-clear", "ok", kind="movie", service_id=1, title="A", result="cleared"),
        row(T2, "remove", "ok", kind="movie", items=1, removed=1),
    ])
    code, out = run(tmp_path, capsys)
    assert code == 0
    assert "0 removals without a Seerr row" in out


def test_seerr_check_skipped_when_seerr_never_logged(tmp_path, capsys):
    write_actions(tmp_path, [row(T1, "remove", "ok", kind="tv", service_id=3, title="C")])
    code, out = run(tmp_path, capsys)
    assert code == 0
    assert "Seerr check skipped" in out


def test_remove_before_first_seerr_row_is_not_judged(tmp_path, capsys):
    write_actions(tmp_path, [
        row(T1, "remove", "ok", kind="tv", service_id=3, title="old"),
        row(T2, "seerr-clear", "ok", kind="movie", service_id=4, title="new"),
    ])
    code, out = run(tmp_path, capsys)
    assert code == 0
    assert "0 removals without a Seerr row" in out


def test_paths_ips_and_hosts_are_redacted_in_output(tmp_path, capsys):
    write_actions(tmp_path, [row(T1, "scan", "failed",
                                 error="cannot reach 192.0.2.7 via http://host.test:8989/api and "
                                       "C:\\Users\\example\\state\\x.json")])
    write_gui(tmp_path, "gui_1.log", [
        f"{T1} abc Traceback (most recent call last):",
        f"{T1} abc OSError: denied 'C:\\\\Users\\\\example\\\\state\\\\y.json'",
    ])
    code, out = run(tmp_path, capsys)
    assert code == 1
    assert "192.0.2.7" not in out
    assert "host.test" not in out
    assert "example" not in out
    assert "<path>" in out and "<ip>" in out and "<host>" in out


def test_malformed_lines_are_counted_not_fatal(tmp_path, capsys):
    write_actions(tmp_path, [row(T1, "scan", "ok")], raw_lines=["{not json"])
    code, out = run(tmp_path, capsys)
    assert code == 0
    assert "1 unreadable line" in out


def test_missing_logs_dir_exits_two(tmp_path, capsys):
    code, out = run(tmp_path / "nope", capsys)
    assert code == 2


def test_bad_since_value_is_a_usage_error(tmp_path, capsys):
    with pytest.raises(SystemExit) as exc:
        check_logs.main(["--logs-dir", str(tmp_path), "--since", "yesterday"])
    assert exc.value.code == 2
