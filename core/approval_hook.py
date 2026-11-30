"""The Claude Code PreToolUse hook for an agent under a gate (N.12, 7.19).

Run as `python -m core.approval_hook <approvals folder> <agent> [--mode ask|scope] [--spend N]`. Claude Code sends the
tool call as JSON on stdin.

--mode ask (the agent asks first): a folder rule the user approved answers at once. Otherwise a request file is written
and this waits for the app's answer.
--mode scope (the agent may edit its own folder): a file change outside the agent's folder asks first; anything else
goes through.
--spend N: a run that has passed N tokens (counted from its transcript) asks first, before any tool call goes through.

If nobody answers in time, the answer is "ask", so Claude Code's own prompt takes over: a missing answer never approves
anything.
"""

import json
import re
import sys
from pathlib import Path
from typing import Any

from core import approvals, gates


def decide(
    base: Path, agent: str, event: dict[str, Any], *, mode: str = "ask", spend: int = 0
) -> tuple[str, str]:
    tool = str(event.get("tool_name", ""))
    spec = event.get("tool_input") if isinstance(event.get("tool_input"), dict) else {}
    cwd = str(event.get("cwd", ""))
    if spend:
        verdict = _spend(base, agent, event, spend, cwd)
        if verdict is not None:
            return verdict
    if mode == "scope":
        if tool not in gates.SCOPE_TOOLS or not gates.outside(gates.target_of(spec), cwd):
            return "allow", "inside the agent's folder or not a file change"
    else:
        if tool not in approvals.TOOLS:
            return "allow", "not a tool this hook gates"
        command = str(spec.get("command", ""))
        if any(approvals.matches(rule, tool, cwd, command) for rule in approvals.rules(base)):
            return "allow", "approved earlier for this folder"
    rid = approvals.request(base, agent, tool, cwd, spec)
    try:
        decision = approvals.wait_for(base, rid)
    finally:
        approvals.finish(base, rid)
    if decision in ("once", "folder"):
        return "allow", "approved in Hippocampus"
    if decision == "deny":
        return "deny", "denied in Hippocampus"
    return "ask", "no answer in Hippocampus yet"


def _spend(
    base: Path, agent: str, event: dict[str, Any], limit: int, cwd: str
) -> tuple[str, str] | None:
    """None when the run is under its gate. Otherwise asks, and the answer decides this call."""
    transcript = str(event.get("transcript_path") or "")
    session = re.sub(r"[^A-Za-z0-9_-]", "", str(event.get("session_id") or ""))
    if not transcript or not session:
        return None
    state = base / "spend" / f"{session}.json"
    used = gates.run_tokens(Path(transcript), state)
    gate = gates.read_state(state)["approved"] or limit
    if used < gate:
        return None
    text = f"This run has used {used:,} tokens; its gate is {gate:,}. Let it go on?"
    rid = approvals.request(base, agent, gates.SPEND_TOOL, cwd, {"text": text})
    try:
        decision = approvals.wait_for(base, rid)
    finally:
        approvals.finish(base, rid)
    if decision in ("once", "folder"):
        gates.approve_past(state, used + limit)
        return "allow", "run let past its token gate in Hippocampus"
    if decision == "deny":
        return "deny", "run stopped at its token gate: denied in Hippocampus"
    return "ask", "run at its token gate: no answer in Hippocampus yet"


def _options(args: list[str]) -> tuple[str, int]:
    mode, spend = "ask", 0
    rest = iter(args)
    for arg in rest:
        if arg == "--mode":
            mode = next(rest, "ask")
        elif arg == "--spend":
            try:
                spend = max(0, int(next(rest, "0")))
            except ValueError:
                spend = 0
    return (mode if mode in ("ask", "scope") else "ask"), spend


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        return 2
    try:
        event = json.load(sys.stdin)
    except ValueError:
        event = {}
    mode, spend = _options(argv[2:])
    verdict, reason = decide(
        Path(argv[0]),
        argv[1],
        event if isinstance(event, dict) else {},
        mode=mode,
        spend=spend,
    )
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": verdict,
                    "permissionDecisionReason": reason,
                }
            }
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
