"""Human gates (7.19): a file change outside the agent's folder asks first, and a run past its token gate asks first."""

import json
from pathlib import Path

import pytest

from core import approval_hook, approvals, gates


def _line(message_id: str, inp: int, out: int, cache: int = 0) -> str:
    usage = {"input_tokens": inp, "output_tokens": out, "cache_read_input_tokens": cache}
    return json.dumps({"type": "assistant", "message": {"id": message_id, "usage": usage}}) + "\n"


def test_a_change_outside_the_folder_is_outside(tmp_path: Path) -> None:
    folder = tmp_path / "agent"
    folder.mkdir()
    assert not gates.outside(str(folder / "notes.md"), str(folder))
    assert not gates.outside("notes.md", str(folder))  # a relative path is inside
    assert gates.outside(str(tmp_path / "other.md"), str(folder))
    assert gates.outside(str(folder / ".." / "other.md"), str(folder))
    assert gates.outside("", str(folder))  # no target known: ask


def test_run_tokens_counts_new_lines_once_and_skips_cache_reads(tmp_path: Path) -> None:
    transcript = tmp_path / "run.jsonl"
    state = tmp_path / "state.json"
    transcript.write_text(_line("m1", 100, 50, cache=9000) + _line("m1", 100, 50), encoding="utf-8")
    assert (
        gates.run_tokens(transcript, state) == 150
    )  # one reply written as two lines: counted once
    with transcript.open("a", encoding="utf-8") as handle:
        handle.write(_line("m2", 10, 5))
        handle.write('{"type": "assistant", "message": {"id": "m3"')  # still being written
    assert gates.run_tokens(transcript, state) == 165
    assert gates.run_tokens(transcript, state) == 165


def test_a_run_past_its_gate_asks_and_a_once_answer_moves_the_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = tmp_path / "approvals"
    transcript = tmp_path / "run.jsonl"
    transcript.write_text(_line("m1", 600, 500), encoding="utf-8")
    asked: list[dict] = []

    def fake_request(base_dir, agent, tool, cwd, spec):  # type: ignore[no-untyped-def]
        asked.append({"tool": tool, "text": spec.get("text")})
        return "r1"

    monkeypatch.setattr(approvals, "request", fake_request)
    monkeypatch.setattr(approvals, "wait_for", lambda base_dir, rid, **kw: "once")
    monkeypatch.setattr(approvals, "finish", lambda base_dir, rid: None)
    event = {
        "session_id": "s-1",
        "transcript_path": str(transcript),
        "tool_name": "Read",
        "cwd": str(tmp_path),
    }
    assert approval_hook.decide(base, "ada", event, spend=1000) == (
        "allow",
        "run let past its token gate in Hippocampus",
    )
    assert asked and asked[0]["tool"] == "Spend" and "1,100 tokens" in asked[0]["text"]
    # The gate moved to 1,100 + 1,000: the same run is under it now, so nothing else is asked.
    asked.clear()
    assert approval_hook.decide(base, "ada", event, spend=1000) == (
        "allow",
        "not a tool this hook gates",
    )
    assert asked == []


def test_a_scope_hook_lets_inside_edits_through_and_asks_for_outside_ones(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = tmp_path / "approvals"
    folder = tmp_path / "agent"
    folder.mkdir()
    asked: list[str] = []
    monkeypatch.setattr(
        approvals, "request", lambda b, a, tool, cwd, spec: asked.append(spec["file_path"]) or "r"
    )
    monkeypatch.setattr(approvals, "wait_for", lambda b, rid, **kw: "deny")
    monkeypatch.setattr(approvals, "finish", lambda b, rid: None)
    inside = {
        "tool_name": "Write",
        "tool_input": {"file_path": str(folder / "a.md")},
        "cwd": str(folder),
    }
    outside = {
        "tool_name": "Write",
        "tool_input": {"file_path": str(tmp_path / "b.md")},
        "cwd": str(folder),
    }
    assert approval_hook.decide(base, "ada", inside, mode="scope")[0] == "allow"
    assert asked == []
    assert approval_hook.decide(base, "ada", outside, mode="scope") == (
        "deny",
        "denied in Hippocampus",
    )
    assert asked == [str(tmp_path / "b.md")]


def test_merge_settings_keeps_one_settings_flag_with_every_hook() -> None:
    merged = approvals.merge_settings(
        [
            "--permission-mode",
            "bypassPermissions",
            "--settings",
            '{"skipDangerousModePermissionPrompt": true}',
            "--settings",
            '{"hooks": {"PreToolUse": [{"matcher": "*"}]}}',
        ]
    )
    assert merged.count("--settings") == 1
    body = json.loads(merged[merged.index("--settings") + 1])
    assert body["skipDangerousModePermissionPrompt"] is True
    assert body["hooks"]["PreToolUse"] == [{"matcher": "*"}]
    assert merged[:2] == ["--permission-mode", "bypassPermissions"]
