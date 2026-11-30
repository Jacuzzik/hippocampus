"""Compact and clear use each CLI's own command; an engine without one gets None (7.24)."""

import pytest

from core import context_commands


@pytest.mark.parametrize(
    ("cli", "action", "line"),
    [
        ("claude", "compact", "/compact"),
        ("claude", "clear", "/clear"),
        ("codex", "compact", "/compact"),
        ("codex", "clear", "/new"),
        ("gemini", "compact", "/compress"),
        ("gemini", "clear", "/clear"),
        ("agy", "compact", None),
        ("", "clear", None),
    ],
)
def test_each_cli_gets_its_own_command(cli: str, action: str, line: str | None) -> None:
    assert context_commands.command(cli, action) == line


def test_the_cli_name_comes_from_the_running_command() -> None:
    assert context_commands.cli_of("codex --model gpt-5 --add-dir /x") == "codex"
    assert context_commands.cli_of("/usr/bin/gemini") == "gemini"
    assert context_commands.cli_of("") == ""


def test_an_unknown_action_is_refused() -> None:
    with pytest.raises(ValueError, match='"action" must be one of'):
        context_commands.command("claude", "restart")
