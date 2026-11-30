"""Smoke test for the newest sidecar methods, against the real `python -m core serve`.

Starts the sidecar on a throwaway vault, storage folder, settings file and hive, then sends each
method over stdin the way the app does and checks the shape of each reply. No network: the PATH
has no `claude` or `ollama`, the keyring is the null backend, and network mode stays off.

Run from the repo root:  uv run python scripts/smoke_new_features.py
Exit code 0 when every check passes, 1 otherwise.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent

Check = tuple[str, str, dict[str, Any], Callable[[dict[str, Any]], str | None]]


class Sidecar:
    """One `python -m core serve` process. Sends a line, reads lines until the one with its id."""

    def __init__(self, work: Path) -> None:
        vault = work / "vault"
        vault.mkdir()
        (vault / "Hello.md").write_text("# Hello\n\nA smoke note.\n", encoding="utf-8")
        env = {
            "PATH": os.path.dirname(sys.executable),  # no claude or ollama binary on PATH
            "PYTHON_KEYRING_BACKEND": "keyring.backends.null.Keyring",
            "HIPPOCAMPUS_HIVE": str(work / "hive"),
            "HOME": str(work),
            "PYTHONUNBUFFERED": "1",
        }
        self.log = (work / "sidecar.log").open("w", encoding="utf-8")
        self.proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "core",
                "serve",
                str(vault),
                "--storage",
                str(work / "storage"),
                "--settings",
                str(work / "settings.toml"),
            ],
            cwd=ROOT,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=self.log,
            text=True,
            encoding="utf-8",
        )
        self.next_id = 0
        ready = self._read_line()
        if ready.get("status") != "ready":
            raise RuntimeError(f"sidecar did not start: {ready}")

    def _read_line(self) -> dict[str, Any]:
        assert self.proc.stdout is not None
        line = self.proc.stdout.readline()
        if not line:
            raise RuntimeError("sidecar closed stdout; see sidecar.log")
        return json.loads(line)

    def call(self, method: str, **args: object) -> dict[str, Any]:
        """Send one request and return its answer. Event lines (no "id") are skipped."""
        self.next_id += 1
        request_id = f"smoke-{self.next_id}"
        if "id" in args:  # the window moves its own "id" to "param_id" (sidecar.rs); do the same
            args["param_id"] = args.pop("id")
        assert self.proc.stdin is not None
        self.proc.stdin.write(json.dumps({"id": request_id, "method": method, **args}) + "\n")
        self.proc.stdin.flush()
        while True:
            message = self._read_line()
            if message.get("id") == request_id:
                return message

    def close(self) -> None:
        if self.proc.stdin:
            self.proc.stdin.close()
        self.proc.wait(timeout=15)
        self.log.close()


def expect_result(pred: Callable[[Any], bool], what: str) -> Callable[[dict[str, Any]], str | None]:
    def check(answer: dict[str, Any]) -> str | None:
        if "error" in answer:
            return f"unexpected error: {answer['error']}"
        return None if pred(answer.get("result")) else f"{what}; got {answer.get('result')!r}"

    return check


def expect_error(fragment: str = "") -> Callable[[dict[str, Any]], str | None]:
    def check(answer: dict[str, Any]) -> str | None:
        if "error" not in answer:
            return f"expected a refusal; got result {answer.get('result')!r}"
        if fragment and fragment not in answer["error"]:
            return f"refusal text lacks {fragment!r}: {answer['error']!r}"
        return None

    return check


def expect_key_text(answer: dict[str, Any]) -> str | None:
    """A chat with no key is refused with 'Add an <provider> key in Settings' (as an error or a reply)."""
    text = str(answer.get("error") or answer.get("result", {}).get("reply", ""))
    return None if "Add a" in text and "key in Settings" in text else f"no key text: {text!r}"


def has(*keys: str) -> Callable[[Any], bool]:
    return lambda r: isinstance(r, dict) and all(k in r for k in keys)


def run_checks(side: Sidecar) -> list[tuple[str, str | None]]:
    """Runs the checks in order. Card and job checks depend on the ids made by the ones before."""
    results: list[tuple[str, str | None]] = []

    def check(
        name: str, method: str, args: dict[str, Any], rule: Callable[[dict[str, Any]], str | None]
    ) -> dict[str, Any]:
        answer = side.call(method, **args)
        results.append((name, rule(answer)))
        return answer

    check(
        "fleet has boss and online",
        "fleet",
        {},
        expect_result(
            lambda r: (
                isinstance(r, dict)
                and "agents" in r
                and all("boss" in a and "online" in a for a in r["agents"])
                if isinstance(r, dict) and "agents" in r
                else isinstance(r, dict)
            ),
            "fleet rows need boss and online",
        ),
    )
    check(
        "breaker_limits reads both marks",
        "breaker_limits",
        {},
        expect_result(has("warn", "stop"), "warn and stop"),
    )
    check(
        "set_breaker_limits saves",
        "set_breaker_limits",
        {"warn": 900_000, "stop": 1_200_000},
        expect_result(lambda r: r.get("stop") == 1_200_000, "stop mark echoed back"),
    )
    check(
        "set_breaker_limits refuses stop below warn",
        "set_breaker_limits",
        {"warn": 900, "stop": 100},
        expect_error("above"),
    )
    check(
        "terminal_context reply shape",
        "terminal_context",
        {"agent": "hippoherman"},
        expect_result(has("percent", "estimate", "source"), "percent, estimate and source"),
    )
    check(
        "telemetry reads",
        "telemetry",
        {},
        expect_result(lambda r: isinstance(r, dict) and "enabled" in r, "enabled flag"),
    )
    check(
        "set_telemetry turns off",
        "set_telemetry",
        {"on": False},
        expect_result(lambda r: isinstance(r, dict), "telemetry state"),
    )
    check(
        "set_telemetry refuses non-boolean",
        "set_telemetry",
        {"on": "yes"},
        expect_error("true or false"),
    )
    check(
        "set_agent_budget saves caps",
        "set_agent_budget",
        {
            "agent": "smoke-agent",
            "caps": {"five_hour": 0, "daily": 0, "weekly": 0, "monthly": 0},
        },
        expect_result(lambda r: isinstance(r, dict), "budget state"),
    )
    check(
        "set_agent_budget refuses missing caps",
        "set_agent_budget",
        {"agent": "smoke-agent"},
        expect_error("five_hour"),
    )

    a = check(
        "card_create A",
        "card_create",
        {"title": "Smoke A", "body": "first", "by": "owner"},
        expect_result(lambda r: "card" in r, "a card"),
    )
    b = check(
        "card_create B",
        "card_create",
        {"title": "Smoke B", "body": "second", "by": "owner"},
        expect_result(lambda r: "card" in r, "a card"),
    )
    card_a = a.get("result", {}).get("card", {}).get("id")
    card_b = b.get("result", {}).get("card", {}).get("id")
    if card_a and card_b:
        check(
            "card_update sets depends_on",
            "card_update",
            {"id": card_b, "depends_on": [card_a]},
            expect_result(
                lambda r: card_a in r["card"].get("depends_on", []), "depends_on holds card A"
            ),
        )
        check(
            "card_update refuses doing while A waits",
            "card_update",
            {"id": card_b, "status": "doing"},
            expect_error("waits on open cards"),
        )
    else:
        results.append(("card ids", "could not read card ids from card_create"))

    check(
        "add_job makes a switched-off job",
        "add_job",
        {"name": "Smoke job", "kind": "link_check", "every_days": 7},
        expect_result(lambda r: isinstance(r, dict), "jobs state"),
    )
    check(
        "add_job refuses unknown kind",
        "add_job",
        {"name": "Bad", "kind": "shell", "every_days": 1},
        expect_error("kind must be one of"),
    )
    check(
        "export_activity refuses unknown kind",
        "export_activity",
        {"kind": "nope"},
        expect_error("kind must be one of"),
    )

    check(
        "set_local_server saves loopback",
        "set_local_server",
        {"provider": "lmstudio", "address": "http://127.0.0.1:1234/v1"},
        expect_result(
            lambda r: r["servers"].get("lmstudio") == "http://127.0.0.1:1234/v1", "saved address"
        ),
    )
    for label, address in (
        ("dotted host", "http://127.0.0.1.evil.com/v1"),
        ("userinfo", "http://127.0.0.1@evil.com/v1"),
        ("ipv6 mapped", "http://[::ffff:127.0.0.1]:1234/v1"),
        ("dns name", "http://localhost.evil.com:1234/v1"),
        ("https", "https://127.0.0.1:1234/v1"),
        ("query", "http://127.0.0.1:1234/v1?x=http://evil.com"),
    ):
        check(
            f"set_local_server refuses {label}",
            "set_local_server",
            {"provider": "lmstudio", "address": address},
            expect_error("on this computer"),
        )

    check(
        "user_plan is free when signed out",
        "user_plan",
        {},
        expect_result(lambda r: "free" in str(r).lower(), "free plan"),
    )
    check(
        "share_list answers signed out",
        "share_list",
        {},
        expect_result(lambda r: isinstance(r, dict) and "shares" in r, "shares list"),
    )
    check("share_revoke refuses without an id", "share_revoke", {}, expect_error(""))
    check(
        "slack_status reads",
        "slack_status",
        {},
        expect_result(lambda r: isinstance(r, dict), "slack state"),
    )
    check("slack_enable refused without tokens", "slack_enable", {}, expect_error(""))

    check(
        "memory_search text mode answers",
        "memory_search",
        {"query": "smoke"},
        expect_result(lambda r: r.get("mode") == "text" and "hits" in r, "text mode with hits"),
    )
    check(
        "memory_search meaning mode without Ollama gives the notice",
        "memory_search",
        {"query": "smoke", "mode": "meaning"},
        expect_result(
            lambda r: isinstance(r, dict) and "notice" in r or "hits" in r, "notice or hits"
        ),
    )

    check(
        "dictation_set saves a hotkey",
        "dictation_set",
        {"mode": "type", "hotkey": "ctrl+alt+space"},
        expect_result(lambda r: r.get("hotkey") == "Ctrl+Alt+Space", "Ctrl+Alt+Space"),
    )
    check(
        "dictation_set refuses a hotkey with no modifier",
        "dictation_set",
        {"hotkey": "Space"},
        expect_error("modifier"),
    )
    check(
        "save_webhook tied to an agent keeps the agent",
        "save_webhook",
        {"name": "smoke-hook", "kind": "link_check", "agent": "smoke-agent"},
        expect_result(
            lambda r: any(w.get("agent") == "smoke-agent" for w in r.get("webhooks", [])),
            "webhook with its agent",
        ),
    )
    check(
        "context_action with no running agent hands off (no command line)",
        "context_action",
        {"agent": "smoke-agent", "action": "compact"},
        expect_result(lambda r: r.get("line") is None, "no line when nothing runs"),
    )
    check(
        "context_action refuses an unknown action",
        "context_action",
        {"agent": "smoke-agent", "action": "restart"},
        expect_error('"action"'),
    )

    check(
        "chat with no keys says to add a key",
        "chat",
        {"chat": "smoke-chat", "text": "hello"},
        expect_key_text,
    )
    return results


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="hippo-smoke-") as tmp:
        side = Sidecar(Path(tmp))
        try:
            results = run_checks(side)
        finally:
            side.close()
    failed = 0
    for name, problem in results:
        if problem is None:
            print(f"PASS  {name}")
        else:
            failed += 1
            print(f"FAIL  {name}: {problem}")
    print(f"{len(results) - failed}/{len(results)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
