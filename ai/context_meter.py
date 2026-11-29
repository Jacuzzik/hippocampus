"""How full each agent's context is, for every engine (7.03).

Each engine is read the best way its CLI allows, and the reading says which way it was got:
  Claude Code  exact: the newest reply's usage in the session file (cli_sessions.context_percent)
  Codex CLI    exact: the newest turn's tokens and the model's own window, from the rollout file
               for the agent's folder
  Gemini CLI, Ollama, Antigravity and any other engine: no per-folder count is readable, so the
               size of the agent's saved screen is counted at about 4 characters a token, against
               an assumed window: estimate

Read only. Nothing here writes or reaches a network.
"""

import json
from pathlib import Path
from typing import Any

from ai import cli_sessions

CHARS_PER_TOKEN = 4
# Window sizes assumed where the CLI does not say (the estimate is marked as one).
ASSUMED_WINDOW = {"gemini-cli": 1_000_000, "antigravity": 1_000_000, "ollama": 32_000}
DEFAULT_WINDOW = 128_000
CLAUDE_WINDOW = 200_000
CODEX_ROOT = Path.home() / ".codex" / "sessions"


def reading(
    agent: str,
    engine: str,
    folder: str | None,
    screen_bytes: int,
    codex_root: Path = CODEX_ROOT,
) -> dict[str, Any]:
    """{"percent", "estimate", "source"} for one agent. percent is 0 to 100."""
    provider = engine.split(" ", 1)[0] if engine else "claude"
    if provider in ("", "claude"):
        return {
            "percent": cli_sessions.context_percent(agent, CLAUDE_WINDOW),
            "estimate": False,
            "source": "Claude Code",
        }
    if provider == "codex" and folder:
        found = codex_reading(folder, codex_root)
        if found is not None:
            used, window = found
            return {"percent": _percent(used, window), "estimate": False, "source": "Codex CLI"}
    window = ASSUMED_WINDOW.get(provider, DEFAULT_WINDOW)
    return {
        "percent": _percent(screen_bytes // CHARS_PER_TOKEN, window),
        "estimate": True,
        "source": f"{provider} screen size (estimate)",
    }


def codex_reading(folder: str, root: Path = CODEX_ROOT) -> tuple[int, int] | None:
    """(tokens in the newest turn, the model's window) for the newest Codex session in `folder`."""
    for path in sorted(root.glob("*/*/*/rollout-*.jsonl"), reverse=True)[:200]:
        cwd = None
        used = window = None
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            payload = row.get("payload") or {}
            if row.get("type") == "session_meta":
                cwd = payload.get("cwd")
            elif payload.get("type") == "token_count":
                info = payload.get("info") or {}
                turn = info.get("last_token_usage") or {}
                if turn.get("total_tokens") and info.get("model_context_window"):
                    used = int(turn["total_tokens"])
                    window = int(info["model_context_window"])
        if cwd == folder and used is not None and window:
            return used, window
    return None


def _percent(used: int, window: int) -> int:
    return min(100, max(0, used * 100 // window)) if window > 0 else 0
