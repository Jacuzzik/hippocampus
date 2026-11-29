"""Per-agent token caps (7.22): each agent's own caps, counted from its own usage."""

from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from core import budget as budgets
from core.session_budget import BudgetPart
from core.settings import Caps, Settings


class Host(BudgetPart):
    def __init__(self, storage: Path) -> None:
        self.storage = storage
        self.settings = Settings()
        self.ledger = budgets.Ledger(storage / "usage.jsonl")
        self.agent_budgets: dict[str, Caps] = {}
        self.allowance = False
        self.notes: list[dict[str, Any]] = []

    def note(self, kind: str, **fields: Any) -> None:
        self.notes.append({"kind": kind, **fields})


NOW = datetime(2026, 11, 28, 12, 0).astimezone()


def test_agent_hits_its_own_cap_and_others_do_not(tmp_path: Path) -> None:
    host = Host(tmp_path)
    host.agent_budgets = {"kevin": Caps(daily=100)}
    host.ledger.add("assistant", 120, NOW, by="kevin")
    host.ledger.add("assistant", 500, NOW, by="pam")  # another agent: not kevin's
    over = host.ledger.overrun_of("agent kevin", Caps(daily=100), NOW, by="kevin")
    assert over is not None and (over.scope, over.window, over.used, over.cap) == (
        "agent kevin",
        "daily",
        120,
        100,
    )
    assert host.ledger.overrun_of("agent pam", Caps(daily=1000), NOW, by="pam") is None


def test_agent_without_caps_is_never_paused(tmp_path: Path) -> None:
    host = Host(tmp_path)
    host.ledger.add("assistant", 10**6, NOW, by="kevin")
    assert host.agent_overrun("kevin") is None


def test_set_agent_budget_saves_and_budget_reports_use(tmp_path: Path) -> None:
    host = Host(tmp_path)
    host.set_agent_budget({"agent": "kevin", "caps": {"daily": 50}})
    assert budgets.load_agent_caps(tmp_path / budgets.AGENT_CAPS_FILE) == {"kevin": Caps(daily=50)}
    host.ledger.add("assistant", 60, datetime.now().astimezone(), by="kevin")
    assert host.agent_overrun("kevin") is not None
    row = host.budget()["agents"]["kevin"]
    assert row["caps"]["daily"] == 50 and row["used"]["daily"] == 60


def test_zero_caps_remove_the_agent(tmp_path: Path) -> None:
    host = Host(tmp_path)
    host.set_agent_budget({"agent": "kevin", "caps": {"daily": 50}})
    host.set_agent_budget({"agent": "kevin", "caps": {}})
    assert host.agent_budgets == {}
    assert budgets.load_agent_caps(tmp_path / budgets.AGENT_CAPS_FILE) == {}


@pytest.mark.parametrize("name", ["", "../etc", "has space", "x" * 65])
def test_bad_agent_name_is_refused(tmp_path: Path, name: str) -> None:
    with pytest.raises(ValueError):
        Host(tmp_path).set_agent_budget({"agent": name, "caps": {"daily": 1}})


def test_bad_file_is_logged_and_ignored(tmp_path: Path) -> None:
    path = tmp_path / budgets.AGENT_CAPS_FILE
    path.write_text("[1, 2]", encoding="utf-8")
    assert budgets.load_agent_caps(path) == {}
