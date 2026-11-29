"""7.14: the activity log can be saved as a Markdown table, with the same filters as the window."""

import json
from pathlib import Path

import pytest

import core.__main__ as sidecar
from core.settings import Settings


def _session(tmp_path: Path) -> sidecar.Session:
    session = sidecar.Session(tmp_path, Settings(), emit=lambda e: None)
    rows = [
        {"ts": "2026-11-01T09:00:00+00:00", "kind": "tool", "agent": "ada", "tool": "a|b"},
        {"ts": "2026-11-10T09:00:00+00:00", "kind": "setting", "agent": "bob", "text": "line\none"},
        {"ts": "2026-11-20T09:00:00+00:00", "kind": "error", "agent": "ada", "text": "boom"},
    ]
    (tmp_path / "activity.jsonl").write_text(
        "".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8"
    )
    return session


def test_export_writes_a_markdown_table_with_the_filters(tmp_path: Path) -> None:
    session = _session(tmp_path)
    result = session.dispatch({"method": "export_activity", "agent": "ada"})
    assert result["rows"] == 2
    text = Path(result["path"]).read_text(encoding="utf-8")
    assert text.startswith("| When | Kind | Agent | What |")
    assert "| 2026-11-20T09:00:00+00:00 | error | ada | boom |" in text
    assert "a\\|b" in text
    assert "bob" not in text


def test_export_keeps_each_row_on_one_line(tmp_path: Path) -> None:
    session = _session(tmp_path)
    text = Path(
        session.dispatch({"method": "export_activity", "kind": "setting"})["path"]
    ).read_text(encoding="utf-8")
    assert "line one" in text
    assert text.count("\n") == 3  # header, rule and one row, each ending in a newline


def test_export_refuses_an_empty_result_and_a_bad_kind(tmp_path: Path) -> None:
    session = _session(tmp_path)
    with pytest.raises(ValueError, match="no activity rows"):
        session.dispatch({"method": "export_activity", "agent": "nobody"})
    with pytest.raises(ValueError, match="kind must be one of"):
        session.dispatch({"method": "export_activity", "kind": "bogus"})
