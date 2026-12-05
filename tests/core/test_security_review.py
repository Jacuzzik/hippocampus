"""One test for each high finding fixed in docs/SECURITY-REVIEW.md."""

import asyncio
import os
import subprocess
import sys
from pathlib import Path

import pytest

from ai.providers import claude_cli
from core import approvals, code_editor, commit_queue, sandbox
from tools.registry import Tool


@pytest.mark.parametrize(
    "command",
    ["npm test & rm -rf x", "npm test <(rm -rf x)", "npm test\rrm -rf x", "npm test |& sh"],
)
def test_a_folder_rule_does_not_cover_a_second_command(tmp_path: Path, command: str) -> None:
    rule = {"tool": "Bash", "folder": str(tmp_path), "prefix": "npm"}
    assert not approvals.matches(rule, "Bash", str(tmp_path), command)


def _repo(path: Path) -> Path:
    path.mkdir()
    for args in (
        ["init", "-q"],
        ["config", "user.email", "test@example.com"],
        ["config", "user.name", "Test"],
    ):
        subprocess.run(["git", *args], cwd=path, check=True)
    (path / "a.md").write_text("a", encoding="utf-8")
    return path


def _planted(repo: Path, marker: Path) -> Path:
    script = repo / ".git" / "hooks" / "pre-commit"
    script.write_text(f"#!/bin/sh\ntouch '{marker.as_posix()}'\n", encoding="utf-8")
    script.chmod(0o755)
    return script


@pytest.mark.skipif(sys.platform == "win32", reason="uses a shell script")
def test_the_apps_git_runs_no_hook_or_fsmonitor_from_the_repository(tmp_path: Path) -> None:
    repo, marker = _repo(tmp_path / "repo"), tmp_path / "ran"
    script = _planted(repo, marker)
    subprocess.run(["git", "config", "core.fsmonitor", str(script)], cwd=repo, check=True)
    commit_queue.commit(repo, ["a.md"], "Add a", "ada")
    (repo / "a.md").write_text("b", encoding="utf-8")
    code_editor.changes(str(repo))
    code_editor.commit(str(repo), ["a.md"], "Change a")
    assert not marker.exists()


def test_the_apps_git_refuses_a_repository_with_its_own_filter(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "repo")
    subprocess.run(["git", "config", "filter.x.clean", "false"], cwd=repo, check=True)
    with pytest.raises(ValueError, match="filter"):
        commit_queue.commit(repo, ["a.md"], "Add a", "ada")


@pytest.mark.skipif(not hasattr(os, "getuid"), reason="no user sockets folder here")
def test_the_sandbox_hides_the_session_sockets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runtime = tmp_path / "run" / str(os.getuid())
    runtime.mkdir(parents=True)
    monkeypatch.setattr(sandbox, "RUNTIME_ROOT", tmp_path / "run")
    monkeypatch.setattr(sandbox.shutil, "which", lambda name: "/usr/bin/bwrap")
    argv = sandbox.wrap(["true"], app_root=tmp_path / "app", home=tmp_path)
    assert argv[argv.index(str(runtime)) - 1] == "--tmpfs"


def test_sandbox_home_is_read_only_except_explicit_work_and_protected_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    for name in (".bashrc", ".profile"):
        (home / name).parent.mkdir(parents=True, exist_ok=True)
        (home / name).write_text("x")
    for name in (".config/autostart", ".config/systemd", "work"):
        (home / name).mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(sandbox.shutil, "which", lambda name: "/usr/bin/bwrap")
    argv = sandbox.wrap(["true"], app_root=tmp_path / "app", home=home, writable=[home / "work"])
    assert argv[argv.index(str(home.resolve())) - 1] == "--ro-bind"
    for name in (".bashrc", ".profile", ".config/autostart", ".config/systemd"):
        path = str((home / name).resolve())
        assert argv[argv.index(path) - 1] == "--ro-bind"
    work = str((home / "work").resolve())
    assert argv[argv.index(work) - 1] == "--bind"


def test_vault_mutations_wait_for_an_approval_and_stop_cancels_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tools.vault_mcp import approval_tools

    called: list[bool] = []
    tool = Tool(
        "delete_note",
        "act",
        "Delete",
        {},
        lambda _args: called.append(True) or "deleted",
        lambda _args: "delete note.md",
    )
    stop_file = tmp_path / "stop"
    guarded = approval_tools({"delete_note": tool}, tmp_path / "approvals", stop_file)
    seen: list[dict[str, object]] = []

    def deny(base: Path, rid: str, **kwargs: object) -> str:
        row = approvals.waiting(base)[0]
        seen.append(row)
        return "deny"

    monkeypatch.setattr(approvals, "wait_for", deny)
    with pytest.raises(RuntimeError, match="not approved"):
        guarded["delete_note"].run({})
    assert not called
    assert seen[0]["diff"] == "delete note.md" and seen[0]["rule"] == ""
    monkeypatch.setattr(approvals, "wait_for", lambda *_args, **_kwargs: "once")
    assert guarded["delete_note"].run({}) == "deleted"
    assert called
    stop_file.touch()
    with pytest.raises(RuntimeError, match="kill switch"):
        guarded["delete_note"].run({})


def test_a_stopped_chat_kills_the_claude_program(monkeypatch: pytest.MonkeyPatch) -> None:
    class Proc:
        returncode: int | None = None
        killed = False

        async def communicate(self) -> tuple[bytes, bytes]:
            await asyncio.sleep(60)
            return b"", b""

        def kill(self) -> None:
            self.killed = True

        async def wait(self) -> int:
            return -9

    proc = Proc()

    async def start(*args: object, **kwargs: object) -> Proc:
        return proc

    monkeypatch.setattr(claude_cli.shutil, "which", lambda name: "claude")
    monkeypatch.setattr(claude_cli.network, "allows_model_calls", lambda: True)
    monkeypatch.setattr(claude_cli.cli_sessions, "get", lambda a: {"id": "x", "started": False})
    monkeypatch.setattr(claude_cli.asyncio, "create_subprocess_exec", start)

    async def stop_it() -> None:
        task = asyncio.create_task(
            claude_cli.ClaudeCliProvider("").chat([{"role": "user", "content": "hi"}], [])
        )
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(stop_it())
    assert proc.killed
