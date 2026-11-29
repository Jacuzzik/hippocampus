"""Context use per engine: Codex is read from its rollout file, the rest are estimated (7.03)."""

import json
from pathlib import Path

from ai import context_meter


def _rollout(root: Path, name: str, cwd: str, used: int, window: int) -> None:
    day = root / "2026" / "11" / "28"
    day.mkdir(parents=True, exist_ok=True)
    rows = [
        {"type": "session_meta", "payload": {"cwd": cwd}},
        {
            "type": "event_msg",
            "payload": {
                "type": "token_count",
                "info": {
                    "last_token_usage": {"total_tokens": used},
                    "model_context_window": window,
                },
            },
        },
    ]
    (day / f"rollout-2026-11-28-{name}.jsonl").write_text(
        "\n".join(json.dumps(r) for r in rows), encoding="utf-8"
    )


def test_codex_reports_its_own_window(tmp_path: Path) -> None:
    _rollout(tmp_path, "a", "/work/site", used=50_000, window=200_000)
    assert context_meter.codex_reading("/work/site", tmp_path) == (50_000, 200_000)
    reply = context_meter.reading("kevin", "codex gpt", "/work/site", 0, tmp_path)
    assert reply == {"percent": 25, "estimate": False, "source": "Codex CLI"}


def test_codex_for_another_folder_falls_back_to_estimate(tmp_path: Path) -> None:
    _rollout(tmp_path, "a", "/work/other", used=50_000, window=200_000)
    reply = context_meter.reading("kevin", "codex gpt", "/work/site", 40_000, tmp_path)
    assert reply["estimate"] is True
    assert reply["percent"] == (40_000 // 4) * 100 // context_meter.DEFAULT_WINDOW


def test_gemini_is_estimated_from_screen_size() -> None:
    reply = context_meter.reading("pam", "gemini-cli gemini-2.5", None, 4_000_000)
    assert reply["estimate"] is True
    assert reply["percent"] == (4_000_000 // 4) * 100 // 1_000_000
    assert "estimate" in reply["source"]


def test_ollama_uses_its_assumed_window() -> None:
    reply = context_meter.reading("pam", "ollama qwen", None, 64_000)
    assert reply["percent"] == (64_000 // 4) * 100 // 32_000


def test_percent_is_capped_at_100() -> None:
    assert context_meter.reading("pam", "ollama qwen", None, 10**9)["percent"] == 100
