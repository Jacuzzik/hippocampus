"""An agent's folder is made and used as its working folder; leaving its tab does not stop its CLI."""

import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from core import terminal
from core.terminal import Terminals

pty = pytest.importorskip("pty", exc_type=ImportError)  # Unix only


def _stub_sessions(monkeypatch: pytest.MonkeyPatch) -> None:
    stub = SimpleNamespace(
        get=lambda agent: {},
        mark_started=lambda agent: None,
        set_engine_for=lambda agent, engine: None,
        has_transcript=lambda session: False,
    )
    monkeypatch.setattr(terminal, "cli_sessions", stub)


def test_a_missing_folder_is_made_and_a_relative_one_goes_in_the_vault(tmp_path: Path) -> None:
    absolute = tmp_path / "made" / "deep"
    assert terminal.ensure_folder(str(absolute), None) == str(absolute.resolve())
    assert absolute.is_dir()

    vault = tmp_path / "vault"
    assert terminal.ensure_folder("ada", str(vault)) == str((vault / "ada").resolve())
    assert (vault / "ada").is_dir()
    assert terminal.ensure_folder(None, str(vault)) is None


def test_a_folder_that_cannot_be_made_is_refused_not_replaced(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("not a folder")
    with pytest.raises(RuntimeError, match="Could not create the agent's folder"):
        terminal.ensure_folder(str(blocker / "child"), None)


def test_the_cli_runs_in_the_agents_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_sessions(monkeypatch)
    folder = tmp_path / "agents" / "ada"
    marker = tmp_path / "cwd.txt"
    code = f"import os, time; open({str(marker)!r}, 'w').write(os.getcwd()); time.sleep(5)"
    monkeypatch.setattr(terminal, "_command", lambda *a, **k: [sys.executable, "-c", code])
    terminals = Terminals(lambda event: None, tmp_path / "screens")
    try:
        terminals.start("ada", "ollama", 24, 80, "qwen2.5:1.5b", str(folder))
        for _ in range(100):
            if marker.exists() and marker.read_text():
                break
            time.sleep(0.05)
        assert folder.is_dir()
        assert marker.read_text() == str(folder.resolve())
    finally:
        terminals.stop("ada")


def test_detach_keeps_the_cli_running_and_start_reattaches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _stub_sessions(monkeypatch)
    terminals = Terminals(lambda event: None, tmp_path / "screens")
    master, slave = pty.openpty()
    proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        start_new_session=True,
        close_fds=True,
    )
    os.close(slave)
    terminals.procs["ada"] = (proc, master)
    terminals.specs["ada"] = ("ollama", "qwen2.5:1.5b")
    try:
        assert terminals.detach("ada") == {"running": True}
        assert proc.poll() is None
        started = terminals.start("ada", "ollama", 24, 80, "qwen2.5:1.5b", str(tmp_path))
        assert started["reattached"] is True
        assert terminals.procs["ada"][0] is proc
        assert proc.poll() is None
    finally:
        proc.kill()
        proc.wait()
        os.close(master)


def test_detach_of_a_stopped_terminal_reports_not_running(tmp_path: Path) -> None:
    terminals = Terminals(lambda event: None, tmp_path / "screens")
    assert terminals.detach("nobody") == {"running": False}
