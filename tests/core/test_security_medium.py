"""One test for each medium finding fixed in docs/SECURITY-REVIEW.md.

The SQL tests read the migration's text. Its behaviour was checked by hand against PGlite (Postgres built for
WebAssembly), not against the live project.
"""

import hashlib
import os
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from core import approvals, mcp_config, sandbox, share, teams

ROOT = Path(__file__).resolve().parents[2]
SQL = (ROOT / "supabase/migrations/20261205_security_fixes.sql").read_text(encoding="utf-8")
TEAM = "00000000-0000-0000-0000-000000000001"


def test_m1_wrong_passwords_are_counted_under_a_row_lock() -> None:
    assert "where s.id = p_id for update;" in SQL


def test_m2_a_link_is_locked_for_a_time_not_for_good() -> None:
    assert "add column if not exists locked_until" in SQL
    assert "hit.locked_until > clock_timestamp()" in SQL
    assert "hit.failed >= 10" not in SQL


def test_m3_the_app_removes_members_changes_codes_and_reports_a_wrong_code() -> None:
    calls: list[tuple[Any, ...]] = []

    def data(*args: object, **_: object) -> list[Any]:
        calls.append(args)
        return []

    service = teams.Teams(data)
    service.remove_member(TEAM, TEAM)
    service.rotate_code(TEAM)
    assert [c[0] for c in calls] == [
        "/rest/v1/rpc/remove_member",
        "/rest/v1/rpc/rotate_join_code",
    ]
    with pytest.raises(ValueError, match="No team has that code"):
        service.join("0123456789ab")
    for part in ("function public.remove_member", "function public.rotate_join_code"):
        assert part in SQL
    assert "too many tries" in SQL


def test_m4_only_the_author_or_owner_deletes_and_changes_are_stamped() -> None:
    assert "created_by = auth.uid() or public.is_team_owner(team_id)" in SQL
    assert 'drop policy if exists "members use items"' in SQL
    assert "new.updated_by := auth.uid();" in SQL


def test_m5_credential_folders_and_files_are_hidden(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sandbox.shutil, "which", lambda _: "/usr/bin/bwrap")
    folders = [".local/share/keyrings", ".docker", ".kube", ".config/gcloud", ".mozilla"]
    for name in folders:
        (tmp_path / name).mkdir(parents=True)
    (tmp_path / ".netrc").write_text("secret", encoding="utf-8")
    argv = sandbox.wrap(["true"], app_root=tmp_path / "app", home=tmp_path)
    pairs = list(zip(argv, argv[1:], strict=False))
    for name in folders:
        assert ("--tmpfs", str(tmp_path / name)) in pairs
    at = argv.index(str((tmp_path / ".netrc").resolve()))
    assert argv[at - 2 : at] == ["--ro-bind", "/dev/null"]
    # A file that is not there gets no rule: bubblewrap would make it.
    assert not any(a.endswith(".git-credentials") for a in argv)


@pytest.mark.parametrize(
    "command",
    [
        "bash x.sh",
        "sh -c ls",
        "zsh x",
        "env ls",
        "python a.py",
        "python3.12 a.py",
        "/usr/bin/python3 a.py",
        "node a.js",
        "npx tsc",
        "uvx ruff",
        "find .",
        "xargs ls",
        "A=1 bash x",
    ],
)
def test_m6_an_interpreter_is_never_approved_for_a_folder(tmp_path: Path, command: str) -> None:
    rid = approvals.request(tmp_path, "ada", "Bash", str(tmp_path), {"command": command})
    assert approvals.waiting(tmp_path)[0]["rule"] == ""
    with pytest.raises(ValueError, match="only be approved once"):
        approvals.answer(tmp_path, rid, "folder")
    old = {"tool": "Bash", "folder": str(tmp_path), "prefix": command.split()[0]}
    assert not approvals.matches(old, "Bash", str(tmp_path), command)


def test_m6_other_commands_can_still_be_approved_for_a_folder() -> None:
    assert approvals.folder_allowed("Bash", "npm test")
    assert approvals.folder_allowed("Edit", "")


def test_m7_new_notes_use_the_higher_cost_and_old_notes_still_open() -> None:
    blob, encrypted = share.seal("hello", "password1")
    assert encrypted and blob.startswith(b"HNOTE2\n")
    assert share.SCRYPT_N[share.MAGIC] == 2**17
    assert share.open_sealed(blob, "password1") == "hello"
    salt, nonce = os.urandom(16), os.urandom(12)
    key = hashlib.scrypt(b"password1", salt=salt, n=2**14, r=8, p=1, dklen=32)
    old = b"HNOTE1\n" + salt + nonce + AESGCM(key).encrypt(nonce, b"old", b"HNOTE1\n")
    assert share.open_sealed(old, "password1") == "old"
    dialog = (ROOT / "app/ui/graph/ShareNote.svelte").read_text(encoding="utf-8")
    assert "anyone who has the link can read the note" in " ".join(dialog.split())


def test_m8_no_window_code_renders_raw_html() -> None:
    found = [p for p in (ROOT / "app/ui").rglob("*.svelte") if "{@html" in p.read_text("utf-8")]
    assert not found


def test_m9_default_tool_servers_take_nothing_published_after_the_lock_day(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    for name, spec in mcp_config.default_servers(str(tmp_path)).items():
        locked = "--before=2026-10-14" if spec["command"] == "npx" else "--exclude-newer"
        assert locked in spec["args"], name
        assert spec["args"].index(locked) < next(
            i for i, a in enumerate(spec["args"]) if "@" in a
        ), name
