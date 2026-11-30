"""Human gates (7.19): two things an agent may not do without asking the user first.

Scope: a file change outside the agent's own folder asks first. Spend: a run that passes a set number of tokens asks
first. Both use the approvals flow (core/approvals.py): the Claude Code hook (core/approval_hook.py) writes a request
and waits for the app's answer. A run's tokens are counted from its transcript, reading only what was added since the
last check, so a long run is not read again from the start on each tool call.
"""

import json
from pathlib import Path
from typing import Any

SCOPE_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
SPEND_TOOL = "Spend"


def target_of(spec: dict[str, Any]) -> str:
    return str(spec.get("file_path") or spec.get("notebook_path") or "")


def outside(target: str, folder: str) -> bool:
    """True when a file change would land outside the agent's folder, or its target is not known."""
    if not target or not folder:
        return True
    try:
        base = Path(folder).resolve()
        path = Path(target)
        path = (base / path) if not path.is_absolute() else path
        return not path.resolve().is_relative_to(base)
    except (OSError, ValueError):
        return True


def run_tokens(transcript: Path, state_path: Path) -> int:
    """Input and output tokens of the run so far. Cache reads are not counted. A reply that Claude Code wrote as
    several lines is counted once, by its message id."""
    state = read_state(state_path)
    try:
        size = transcript.stat().st_size
    except OSError:
        return int(state["tokens"])
    if size < int(state["offset"]):
        state = {
            **state,
            "offset": 0,
            "tokens": 0,
            "seen": [],
        }  # the transcript was rewritten: count again
    seen = set(state["seen"])
    with transcript.open("rb") as handle:
        handle.seek(int(state["offset"]))
        data = handle.read()
    end = (
        data.rfind(b"\n") + 1
    )  # only whole lines; a line still being written waits for the next call
    for line in data[:end].splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        message = row.get("message") if isinstance(row, dict) else None
        usage = message.get("usage") if isinstance(message, dict) else None
        if not isinstance(usage, dict):
            continue
        message_id = str(message.get("id") or "")
        if message_id and message_id in seen:
            continue
        if message_id:
            seen.add(message_id)
        state["tokens"] = int(state["tokens"]) + int(usage.get("input_tokens") or 0)
        state["tokens"] += int(usage.get("output_tokens") or 0)
    state["offset"] = int(state["offset"]) + end
    state["seen"] = sorted(seen)[-5000:]
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state), encoding="utf-8")
    return int(state["tokens"])


def read_state(path: Path) -> dict[str, Any]:
    """The saved count for a run: its offset and tokens, the message ids counted, and the amount the user let it pass."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    return {
        "offset": int(data.get("offset") or 0),
        "tokens": int(data.get("tokens") or 0),
        "seen": list(data.get("seen") or []),
        "approved": int(data.get("approved") or 0),
    }


def approve_past(state_path: Path, tokens: int) -> None:
    """Record that the user let the run go on past this many tokens; the next gate is one set amount later."""
    state = read_state(state_path)
    state["approved"] = tokens
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state), encoding="utf-8")
