"""7.15: the owner can add a scheduled job of a known kind; it starts switched off and survives a reload."""

from pathlib import Path

import pytest

import core.__main__ as sidecar
from core import jobs
from core.settings import Settings


def test_a_new_job_starts_off_gets_a_unique_id_and_is_kept(tmp_path: Path) -> None:
    session = sidecar.Session(tmp_path, Settings(), emit=lambda e: None)
    first = session.dispatch(
        {"method": "add_job", "name": "Check Docs!", "kind": "link_check", "every_days": 3}
    )
    second = session.dispatch(
        {"method": "add_job", "name": "check docs", "kind": "link_check", "every_days": 3}
    )
    added = [j for j in second["jobs"] if j["id"] not in {d["id"] for d in jobs.DEFAULTS}]
    assert [j["id"] for j in added] == ["check-docs", "check-docs-2"]
    assert all(j["enabled"] is False and j["every_days"] == 3 for j in added)
    assert any(j["id"] == "check-docs" for j in first["jobs"])
    reloaded = jobs.load(tmp_path / "jobs.json")
    assert {j.id for j in reloaded} >= {"check-docs", "check-docs-2"}


def test_bad_input_is_refused(tmp_path: Path) -> None:
    session = sidecar.Session(tmp_path, Settings(), emit=lambda e: None)
    with pytest.raises(ValueError, match="kind must be one of"):
        session.dispatch({"method": "add_job", "name": "x", "kind": "shell", "every_days": 1})
    with pytest.raises(ValueError, match="name of 1 to 60"):
        session.dispatch({"method": "add_job", "name": "  ", "kind": "link_check", "every_days": 1})
    with pytest.raises(ValueError, match="whole number from 1 to 365"):
        session.dispatch({"method": "add_job", "name": "x", "kind": "link_check", "every_days": 0})
    with pytest.raises(ValueError, match="whole number from 1 to 365"):
        session.dispatch(
            {"method": "add_job", "name": "x", "kind": "link_check", "every_days": True}
        )
