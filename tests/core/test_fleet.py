"""The live fleet file: one row per agent, written only when it changes, never with a command or key."""

import json
from pathlib import Path

import core.__main__ as sidecar
from core import fleet
from core.settings import Settings


def _info(agent: str) -> dict[str, object]:
    return {
        "a": {"status": "Working", "model": "opus", "command": "claude --secret-flag"},
        "b": {"status": None, "crashed": 1},
        "c": {"status": None},
        "d": {"status": "Idle", "model": "sonnet"},
    }[agent]


def _rows() -> list[dict[str, object]]:
    return fleet.build(
        [("a", "Ada"), ("b", "Bo"), ("c", "Cy"), ("d", "Di")],
        _info,
        lambda agent: 42,
        lambda agent: 3 if agent == "a" else 0,
        {"a": 100.0, "b": 50.0},
        {"a": 200.0},
    )


def test_each_agent_gets_a_status_and_a_stopped_agent_shows_no_live_numbers() -> None:
    rows = {r["id"]: r for r in _rows()}
    assert rows["a"]["status"] == "working" and rows["a"]["context_percent"] == 42
    assert rows["a"]["inbox"] == 3 and rows["a"]["model"] == "opus"
    assert rows["b"]["status"] == "crashed" and rows["b"]["crashed"] == 1
    assert rows["b"]["started"] is None and rows["b"]["context_percent"] is None
    assert rows["c"]["status"] == "stopped"
    assert rows["d"]["status"] == "idle"
    assert "secret-flag" not in json.dumps(rows)


def test_the_file_is_written_only_when_a_row_changes(tmp_path: Path) -> None:
    rows = _rows()
    assert fleet.write(tmp_path, rows, 1000.0)
    held = json.loads((tmp_path / fleet.NAME).read_text(encoding="utf-8"))
    assert held["format"] == fleet.FORMAT and len(held["agents"]) == 4
    assert not fleet.write(tmp_path, rows, 1010.0)
    # Output a few seconds later, in the same minute, is not a change.
    rows[0]["last_output"] = 210.0
    assert not fleet.write(tmp_path, rows, 1020.0)
    rows[2]["status"] = "idle"
    assert fleet.write(tmp_path, rows, 1030.0)


def test_the_fleet_call_lists_the_main_agent(tmp_path: Path) -> None:
    session = sidecar.Session(tmp_path, Settings())
    found = session.dispatch({"method": "fleet"})
    assert found["path"].endswith("fleet.json")
    assert found["agents"][0]["id"] == "hippoherman"
    assert found["agents"][0]["status"] == "stopped"


def test_traces_take_a_limit_for_the_replay(tmp_path: Path, monkeypatch: object) -> None:
    session = sidecar.Session(tmp_path, Settings())
    asked: list[int] = []

    def trace(agent: str, limit: int = 100) -> list[dict[str, object]]:
        asked.append(limit)
        return []

    monkeypatch.setattr(sidecar.cli_sessions, "tool_trace", trace)  # type: ignore[attr-defined]
    session.dispatch({"method": "terminal_traces", "agent": "a", "limit": 300})
    session.dispatch({"method": "terminal_traces", "agent": "a", "limit": 9999})
    assert asked == [300, 100]


def test_remote_control_status_is_read_from_the_terminal_screen(tmp_path: Path) -> None:
    session = sidecar.Session(tmp_path, Settings())
    terms = session.terminals
    assert session.dispatch({"method": "remote_status", "agent": "a"})["state"] == "stopped"

    class Running:
        def poll(self) -> None:
            return None

    terms.procs["a"] = (Running(), 0)  # type: ignore[assignment]
    assert terms.remote_status("a")["state"] == "off"
    terms.remote_sent["a"] = 1.0
    terms.screens["a"] = bytearray(b"\x1b[1mworking\x1b[0m")
    assert terms.remote_status("a") == {"state": "waiting", "url": None}
    terms.screens["a"] += b"Remote control: \x1b[4mhttps://claude.ai/code/session_x1\x1b[0m."
    assert terms.remote_status("a") == {
        "state": "connected",
        "url": "https://claude.ai/code/session_x1",
    }
    terms.procs.clear()


def test_each_row_says_who_it_reports_to_and_whether_its_cli_is_running() -> None:
    boss = {"id": "hippoherman", "name": "Hippoherman"}
    rows = {
        r["id"]: r
        for r in fleet.build(
            [("a", "Ada"), ("b", "Bo"), ("c", "Cy"), ("d", "Di")],
            _info,
            lambda agent: 42,
            lambda agent: 0,
            {},
            {},
            lambda agent: None if agent == "d" else boss,
        )
    }
    assert rows["a"]["online"] is True and rows["d"]["online"] is True
    assert rows["b"]["online"] is False and rows["c"]["online"] is False
    assert rows["a"]["boss"] == boss and rows["d"]["boss"] is None
    assert rows["b"]["boss"] == boss
    assert "boss" in _rows()[0] and _rows()[0]["online"] is True


def test_the_fleet_call_names_the_orchestrator_as_boss_of_an_added_agent(tmp_path: Path) -> None:
    from core import added_agents

    session = sidecar.Session(tmp_path, Settings())
    added_agents.save(
        session.agents_path,
        [
            {"id": "ada", "name": "Ada"},
            {"id": "bo", "name": "Bo", "lead": "ada"},
            {"id": "cy", "name": "Cy", "lead": "nobody"},
            {"id": "dee", "name": "Dee", "lead": "dee"},
        ],
    )
    rows = {r["id"]: r for r in session.dispatch({"method": "fleet"})["agents"]}
    orchestrator = {"id": "hippoherman", "name": "Hippoherman"}
    assert rows["hippoherman"]["boss"] is None
    assert rows["ada"]["boss"] == orchestrator
    assert rows["bo"]["boss"] == {"id": "ada", "name": "Ada"}
    assert rows["cy"]["boss"] == orchestrator  # a lead that does not exist falls back
    assert rows["dee"]["boss"] == orchestrator  # an agent is never its own lead
    assert all(r["online"] is False for r in rows.values())
