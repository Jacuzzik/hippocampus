"""The chosen model reaches each CLI, and the OpenAI engine runs OpenCode with the saved key, never the Codex CLI."""

import pytest

from core import terminal


@pytest.fixture
def clis(monkeypatch: pytest.MonkeyPatch) -> None:
    # Every CLI is "installed", so the command is built without touching the real PATH.
    monkeypatch.setattr(terminal.shutil, "which", lambda name: f"/fake/{name}")
    monkeypatch.setattr(terminal, "cli_sessions", _NoSessions())


class _NoSessions:
    def get(self, agent: str) -> dict[str, str]:
        return {"id": "session-1"}

    def has_transcript(self, session: str) -> bool:
        return False


@pytest.mark.parametrize(
    ("provider", "model", "expected"),
    [
        ("codex", "gpt-5.5", ["--model", "gpt-5.5"]),
        ("gemini-cli", "gemini-2.5-pro", ["--model", "gemini-2.5-pro"]),
        ("antigravity", "gemini-3.8-flash-high", ["--model", "gemini-3.8-flash-high"]),
        ("claude", "claude-opus-5-5", ["--model", "claude-opus-5-5"]),
    ],
)
def test_the_model_is_passed_to_the_cli(
    clis: None, provider: str, model: str, expected: list[str]
) -> None:
    argv = terminal._command("ada", provider, model)
    assert argv[argv.index(expected[0]) : argv.index(expected[0]) + 2] == expected


def test_ollama_runs_the_model_with_run(clis: None) -> None:
    assert terminal._command("ada", "ollama", "qwen2.5:1.5b") == [
        "/fake/ollama",
        "run",
        "qwen2.5:1.5b",
    ]


def test_openai_runs_opencode_with_the_openai_model_not_codex(clis: None) -> None:
    argv = terminal._command("ada", "openai", "gpt-5.5")
    assert argv == ["/fake/opencode", "-m", "openai/gpt-5.5"]
    assert "codex" not in " ".join(argv)


def test_an_api_provider_with_no_model_is_refused(clis: None) -> None:
    with pytest.raises(RuntimeError, match="Pick a model for openai first"):
        terminal._command("ada", "openai", "")
