"""The circuit breaker: a loop, a run of failures, a full context or repeated crashes, each steered once."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import core.__main__ as sidecar
from core import breaker
from core.settings import Settings

NOW = datetime(2026, 11, 23, 12, 0, tzinfo=UTC)


def _calls(n: int, status: str = "done", detail: str = "ls") -> list[dict[str, Any]]:
    return [{"tool": "Bash", "detail": detail, "status": status} for _ in range(n)]


def test_a_quiet_agent_is_healthy() -> None:
    found = breaker.assess("a", _calls(2) + _calls(3, detail="pwd"), 30, [], NOW)
    assert found["level"] == "healthy" and found["reasons"] == []


def test_the_same_call_warns_at_three_and_trips_at_five() -> None:
    assert breaker.assess("a", _calls(3), None, [], NOW)["level"] == "warn"
    found = breaker.assess("a", _calls(5), None, [], NOW)
    assert found["level"] == "tripped"
    line = breaker.steer_text(found["reasons"][0], "/compact")
    assert line is not None and "5 times in a row" in line


def test_a_run_of_failures_trips() -> None:
    trace = [{"tool": "Bash", "detail": f"try {i}", "status": "failed"} for i in range(6)]
    found = breaker.assess("a", trace + _calls(2, detail="x"), None, [], NOW)
    assert [r["kind"] for r in found["reasons"]] == ["failing"]
    assert found["level"] == "tripped"


def test_a_full_context_is_steered_with_the_compact_prompt() -> None:
    assert breaker.assess("a", [], 85, [], NOW)["level"] == "warn"
    found = breaker.assess("a", [], 95, [], NOW)
    assert breaker.steer_text(found["reasons"][0], "/compact keep it") == "/compact keep it"


def test_three_crashes_in_15_minutes_trip_but_are_not_typed_to_the_agent() -> None:
    rows = [
        {"source": "agent a", "at": (NOW - timedelta(minutes=m)).isoformat()} for m in (1, 5, 9)
    ] + [{"source": "agent b", "at": NOW.isoformat()}]
    found = breaker.assess("a", [], None, rows, NOW)
    assert found["level"] == "tripped"
    assert breaker.steer_text(found["reasons"][0], "/compact") is None
    old = [{"source": "agent a", "at": (NOW - timedelta(hours=1)).isoformat()}] * 3
    assert breaker.assess("a", [], None, old, NOW)["level"] == "healthy"


def test_a_tripped_running_agent_is_steered_once_per_cooldown(
    tmp_path: Path, monkeypatch: Any
) -> None:
    session = sidecar.Session(tmp_path, Settings())
    typed: list[tuple[str, str]] = []
    monkeypatch.setattr(session.terminals, "send_line", lambda a, t: typed.append((a, t)))
    monkeypatch.setattr(sidecar.cli_sessions, "tool_trace", lambda agent, limit: _calls(6))
    row = {"id": "hippoherman", "status": "working", "context_percent": 10}
    session._check_breakers([row])
    session._check_breakers([row])
    assert len(typed) == 1 and "Circuit breaker" in typed[0][1]
    state = session.dispatch({"method": "breakers"})["breakers"]
    assert state[0]["level"] == "tripped"
    stopped = {"id": "hippoherman", "status": "stopped", "context_percent": None}
    session.breaker_sent.clear()
    session._check_breakers([stopped])
    assert len(typed) == 1


def test_desktop_alerts_go_out_for_something_new_only(tmp_path: Path) -> None:
    events: list[dict[str, Any]] = []
    session = sidecar.Session(tmp_path, Settings(), emit=events.append)
    session._alert_new()  # the first check only counts
    session.dispatch(
        {"method": "task_send", "to": "hippoherman", "from": "user", "subject": "s", "body": "b"}
    )
    from core import inbox

    inbox.send(session.hive_path, "hippoherman", inbox.USER, "Done", "It is done.")
    session.asks.open("c1", "Which folder?")
    events.clear()
    session._alert_new()
    titles = [e["title"] for e in events if e.get("event") == "alert"]
    assert titles == ["A message for you", "A question is waiting"]
    events.clear()
    session._alert_new()
    assert [e for e in events if e.get("event") == "alert"] == []


def test_a_trip_climbs_steer_constrain_stop_one_cooldown_at_a_time() -> None:
    t0 = NOW.timestamp()
    gap = breaker.COOLDOWN_S
    assert breaker.next_stage("healthy", True, t0, t0) == "steer"
    assert breaker.next_stage("steer", True, t0, t0 + gap - 1) == "steer"
    assert breaker.next_stage("steer", True, t0, t0 + gap) == "constrain"
    assert breaker.next_stage("constrain", True, t0, t0 + gap) == "stop"
    assert breaker.next_stage("stop", True, t0, t0 + 9 * gap) == "stop"
    assert breaker.next_stage("stop", False, t0, t0 + gap) == "healthy"


def test_tokens_this_month_warn_then_trip() -> None:
    warn = breaker.assess("a", [], None, [], NOW, tokens=breaker.TOKEN_WARN)
    assert warn["level"] == "warn" and warn["reasons"][0]["kind"] == "spending"
    trip = breaker.assess("a", [], None, [], NOW, tokens=breaker.TOKEN_TRIP)
    assert trip["level"] == "tripped"
    assert breaker.steer_text(trip["reasons"][0], "/compact") is not None
    assert breaker.assess("a", [], None, [], NOW, tokens=5)["level"] == "healthy"


def test_a_stuck_agent_is_constrained_by_message_then_stopped(
    tmp_path: Path, monkeypatch: Any
) -> None:
    from core import inbox

    session = sidecar.Session(tmp_path, Settings())
    stopped: list[str] = []
    monkeypatch.setattr(session.terminals, "send_line", lambda a, t: None)
    monkeypatch.setattr(session.terminals, "stop", lambda a: stopped.append(a))
    monkeypatch.setattr(sidecar.cli_sessions, "tool_trace", lambda agent, limit: _calls(6))
    row = {"id": "hippoherman", "status": "working", "context_percent": 10}
    session._check_breakers([row])
    assert session.breakers["hippoherman"]["stage"] == "steer"
    session.breaker_stage["hippoherman"] = ("steer", 0.0)  # a trip that has lasted a cooldown
    session._check_breakers([row])
    assert session.breakers["hippoherman"]["stage"] == "constrain"
    to_agent = inbox.pending(session.hive_path, "hippoherman")
    assert any("constrained" in m["subject"] for _, m in to_agent)
    session.breaker_stage["hippoherman"] = ("constrain", 0.0)
    session._check_breakers([row])
    assert session.breakers["hippoherman"]["stage"] == "stop"
    assert stopped == ["hippoherman"]
    to_user = inbox.pending(session.hive_path, inbox.USER)
    assert any("is at stop" in m["subject"] for _, m in to_user)
    rows = session.dispatch({"method": "fleet"})["agents"]
    assert rows[0]["stage"] == "stop"
