"""Token budgets: caps per day, week and month, for the whole app and for the assistant.

Usage is one JSON line per model reply in data/storage/usage.jsonl. Windows start 5 hours ago (a
rolling window), at local midnight, Monday, or the 1st of the month.
"""

import json
import logging
import re
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from core.settings import CAP_WINDOWS, Caps

logger = logging.getLogger("hippocampus.budget")


@dataclass(frozen=True)
class Overrun:
    scope: str
    window: str
    used: int
    cap: int

    def as_dict(self) -> dict[str, object]:
        return {"scope": self.scope, "window": self.window, "used": self.used, "cap": self.cap}


def window_start(window: str, now: datetime) -> datetime:
    if window == "five_hour":
        return now - timedelta(hours=5)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if window == "daily":
        return midnight
    if window == "weekly":
        return midnight - timedelta(days=midnight.weekday())
    return midnight.replace(day=1)


AGENT_CAPS_FILE = "agent_budgets.json"
AGENT_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


def load_agent_caps(path: Path) -> dict[str, Caps]:
    """Each agent's own caps, by agent id. Missing file: none. A bad file is logged and ignored."""
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logger.exception("agent budget file %s is unreadable; no agent caps applied", path)
        return {}
    if not isinstance(raw, dict):
        logger.error("agent budget file %s is not an object; no agent caps applied", path)
        return {}
    return {
        name: Caps(**{w: int(row.get(w) or 0) for w in CAP_WINDOWS})
        for name, row in raw.items()
        if isinstance(row, dict) and AGENT_ID.fullmatch(name)
    }


def save_agent_caps(path: Path, caps: dict[str, Caps]) -> None:
    """Write every agent's caps. An agent with no cap in any window is left out."""
    rows = {
        name: {w: getattr(c, w) for w in CAP_WINDOWS}
        for name, c in caps.items()
        if any(getattr(c, w) > 0 for w in CAP_WINDOWS)
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(rows, indent=2), encoding="utf-8")
    tmp.replace(path)


class Ledger:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()

    def add(
        self, agent: str, tokens: int, now: datetime | None = None, by: str | None = None
    ) -> None:
        """Record tokens. `by` names the agent they were used for, when `agent` is a shared label such as "assistant"."""
        if tokens <= 0:
            return
        when = (now or datetime.now().astimezone()).isoformat()
        row: dict[str, object] = {"ts": when, "agent": agent, "tokens": tokens}
        if by:
            row["by"] = by
        line = json.dumps(row)
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as out:
                out.write(line + "\n")

    def by_agent(self, window: str, now: datetime) -> dict[str, int]:
        """Tokens each agent used in the current window, biggest first."""
        start = window_start(window, now)
        totals: dict[str, int] = {}
        with self._lock:
            lines = (
                self.path.read_text(encoding="utf-8").splitlines() if self.path.is_file() else []
            )
        for line in lines:
            try:
                row = json.loads(line)
                when = datetime.fromisoformat(row["ts"])
                tokens = int(row.get("tokens", 0))
            except (ValueError, KeyError, TypeError):
                continue
            if when >= start and tokens > 0:
                name = str(row.get("agent") or "unknown")
                totals[name] = totals.get(name, 0) + tokens
        return dict(sorted(totals.items(), key=lambda item: (-item[1], item[0])))

    def used(
        self, window: str, now: datetime, agent: str | None = None, by: str | None = None
    ) -> int:
        """Tokens used in the current window. `agent` None counts every agent (the app).
        `by` counts only the tokens recorded for that named agent (7.22 per-agent caps)."""
        start = window_start(window, now)
        total = 0
        with self._lock:
            lines = (
                self.path.read_text(encoding="utf-8").splitlines() if self.path.is_file() else []
            )
        for line in lines:
            try:
                row = json.loads(line)
                when = datetime.fromisoformat(row["ts"])
            except (ValueError, KeyError, TypeError):
                logger.warning("skipping a malformed usage line")
                continue
            if when >= start and (agent is None or row.get("agent") == agent):
                if by is None or row.get("by", row.get("agent")) == by:
                    total += int(row.get("tokens", 0))
        return total

    def first_overrun(
        self, scopes: dict[str, tuple[Caps, str | None]], now: datetime | None = None
    ) -> Overrun | None:
        """The first cap already reached, checked scope by scope. None when every cap has room."""
        when = now or datetime.now().astimezone()
        for scope, (caps, agent) in scopes.items():
            found = self.overrun_of(scope, caps, when, agent=agent)
            if found is not None:
                return found
        return None

    def overrun_of(
        self,
        scope: str,
        caps: Caps,
        when: datetime,
        agent: str | None = None,
        by: str | None = None,
    ) -> Overrun | None:
        """The first window of `caps` already used up, for the tokens of `agent` or `by` (None: all)."""
        for window in CAP_WINDOWS:
            cap = getattr(caps, window)
            if cap <= 0:
                continue
            used = self.used(window, when, agent, by)
            if used >= cap:
                return Overrun(scope, window, used, cap)
        return None
