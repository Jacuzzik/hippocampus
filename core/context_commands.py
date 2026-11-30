"""Compact and clear for each engine's own CLI (7.24).

Claude Code, Codex and Gemini CLI each have a command that shortens the chat (compact) or empties it (clear).
The command is typed into the agent's terminal. An engine with no such command for an action gets a handoff and a
restart instead, which the app does (the agent writes its handoff note, and its next start loads it).
"""

COMMANDS: dict[str, dict[str, str]] = {
    "claude": {"compact": "/compact", "clear": "/clear"},
    "codex": {"compact": "/compact", "clear": "/new"},
    "gemini": {"compact": "/compress", "clear": "/clear"},
}
ACTIONS = ("compact", "clear")


def cli_of(command_line: str) -> str:
    """The CLI's program name from the command an agent's terminal runs, e.g. "codex --model x" -> "codex"."""
    parts = command_line.split()
    return parts[0].rsplit("/", 1)[-1] if parts else ""


def command(cli: str, action: str) -> str | None:
    """The command the CLI has for the action, or None when it has none (the app then hands off and restarts)."""
    if action not in ACTIONS:
        raise ValueError(f'"action" must be one of: {", ".join(ACTIONS)}')
    return COMMANDS.get(cli, {}).get(action)
