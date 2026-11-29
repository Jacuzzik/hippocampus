"""Local telemetry (7.31): off by default, one local file, switched in the settings file."""

import json
from pathlib import Path

import core.__main__ as sidecar
from core import telemetry
from core.settings import Settings, load_settings


def test_telemetry_is_off_by_default_and_writes_nothing(tmp_path: Path) -> None:
    assert Settings().telemetry is False
    assert load_settings(tmp_path / "missing.toml").telemetry is False
    assert telemetry.record(tmp_path, False, "breaker_stage", stage="steer") is False
    assert not telemetry.path(tmp_path).exists()


def test_when_on_each_event_is_one_local_line(tmp_path: Path) -> None:
    assert telemetry.record(tmp_path, True, "breaker_stage", stage="steer", reasons="looping")
    assert telemetry.record(tmp_path, True, "breaker_stage", stage="stop", reasons="none")
    rows = [json.loads(x) for x in telemetry.path(tmp_path).read_text().splitlines()]
    assert [r["stage"] for r in rows] == ["steer", "stop"]
    assert all(set(r) == {"at", "event", "stage", "reasons"} for r in rows)


def test_the_switch_is_saved_in_the_settings_file_and_read_back(tmp_path: Path) -> None:
    path = tmp_path / "settings.toml"
    path.write_text("[agents]\nshell = true\n", encoding="utf-8")
    session = sidecar.Session(tmp_path / "s", Settings(), settings_path=path)
    assert session.dispatch({"method": "telemetry"})["enabled"] is False
    on = session.dispatch({"method": "set_telemetry", "on": True})
    assert on["enabled"] is True and on["path"].endswith("telemetry.jsonl")
    assert load_settings(path).telemetry is True and load_settings(path).agent_shell is True
    with __import__("pytest").raises(ValueError, match="true or false"):
        session.dispatch({"method": "set_telemetry", "on": "yes"})
