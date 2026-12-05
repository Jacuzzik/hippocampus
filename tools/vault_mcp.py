"""The vault tools for the Claude Code chat, served over MCP on stdio: `python -m tools.vault_mcp <vault>`.

The chat's Claude Code session can only use these tools, so it can search, read, create, edit and delete notes
through the same checks as the app (hub notes stay protected) and has no shell.
"""

import json
import sys
import threading
from pathlib import Path
from typing import Any

from core import approvals
from core.settings import ROOT
from core.vault import open_index
from tools.registry import Tool
from tools.vault_tools import vault_tools

PROTOCOL = "2024-11-05"
# The vault tools the Claude Code sessions may call; the names match tools/vault_tools.py.
VAULT_TOOLS = (
    "search_notes",
    "read_note",
    "search_documents",
    "read_document",
    "create_note",
    "edit_note",
    "delete_note",
    "list_folders",
    "move_note",
    "export_note",
    "set_note_status",
)


def mcp_config(vault: str, approvals_dir: str | None = None, stop_file: str | None = None) -> str:
    """The Claude Code --mcp-config value that starts this server for a vault."""
    server = {
        "command": sys.executable,
        "args": ["-m", "tools.vault_mcp", vault, approvals_dir or "", stop_file or ""],
        "env": {"PYTHONPATH": str(ROOT)},
    }
    return json.dumps({"mcpServers": {"vault": server}})


def approval_tools(
    tools: dict[str, Any], approvals_dir: Path, stop_file: Path, *, agent: str = "hippoherman"
) -> dict[str, Any]:
    """Put every note-changing tool behind the app's approval cards and stop marker."""
    guarded = dict(tools)
    for name, tool in tools.items():
        if getattr(tool, "tier", "read") not in ("write", "act"):
            continue

        def run(args: dict[str, Any], *, tool: Tool = tool, name: str = name) -> str:
            if stop_file.exists():
                raise RuntimeError("stopped by the kill switch")
            preview_fn = getattr(tool, "preview", None)
            preview = preview_fn(args) if preview_fn else f"{name}: {args}"
            rid = approvals.request(approvals_dir, agent, "Vault note change", str(ROOT), {})
            pending = approvals_dir / "pending" / f"{rid}.json"
            try:
                row = json.loads(pending.read_text(encoding="utf-8"))
                row.update(file=name, diff=preview)
                pending.write_text(json.dumps(row), encoding="utf-8")
                decision = approvals.wait_for(approvals_dir, rid, stop_file=stop_file)
            finally:
                approvals.finish(approvals_dir, rid)
            if decision not in ("once", "folder"):
                raise RuntimeError("note change was not approved")
            if stop_file.exists():
                raise RuntimeError("stopped by the kill switch")
            return tool.run(args)

        guarded[name] = type(tool)(
            name=tool.name,
            tier=tool.tier,
            description=tool.description,
            parameters=tool.parameters,
            run=run,
            preview=tool.preview,
        )
    return guarded


def _ok(mid: int | str | None, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def _text(mid: int | str | None, text: str, error: bool = False) -> dict[str, Any]:
    return _ok(mid, {"content": [{"type": "text", "text": text}], "isError": error})


def handle(msg: dict[str, Any], tools: dict[str, Any]) -> dict[str, Any] | None:
    mid = msg.get("id")
    if mid is None:  # a notification: nothing to answer
        return None
    method = msg.get("method")
    if method == "initialize":
        return _ok(
            mid,
            {
                "protocolVersion": PROTOCOL,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "vault", "version": "1"},
            },
        )
    if method == "tools/list":
        listed = [
            {"name": t.name, "description": t.description, "inputSchema": t.parameters}
            for t in tools.values()
        ]
        return _ok(mid, {"tools": listed})
    if method == "tools/call":
        params = msg.get("params") or {}
        tool = tools.get(params.get("name"))
        if tool is None:
            return _text(mid, f"unknown tool: {params.get('name')}", error=True)
        try:
            return _text(mid, tool.run(params.get("arguments") or {}))
        except Exception as cause:  # the model sees the reason, the server keeps running
            return _text(mid, str(cause), error=True)
    return {
        "jsonrpc": "2.0",
        "id": mid,
        "error": {"code": -32601, "message": f"unknown method: {method}"},
    }


def main() -> None:
    vault = Path(sys.argv[1]).resolve()
    approvals_dir = (
        Path(sys.argv[2])
        if len(sys.argv) > 2 and sys.argv[2]
        else ROOT / "data" / "storage" / "approvals"
    )
    stop_file = (
        Path(sys.argv[3])
        if len(sys.argv) > 3 and sys.argv[3]
        else approvals_dir / "assistant.stopped"
    )
    indexer = open_index(vault, ROOT / "data" / "storage")
    tools = approval_tools(vault_tools(indexer, threading.RLock()), approvals_dir, stop_file)
    for line in sys.stdin:
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        reply = handle(msg, tools)
        if reply is not None:
            sys.stdout.write(json.dumps(reply) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
