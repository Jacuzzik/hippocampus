"""Token budgets and the network state."""

from dataclasses import asdict
from datetime import datetime
from typing import Any

from ai import network
from core import budget as budgets
from core.session_shared import _whole
from core.settings import (
    CAP_WINDOWS,
    Caps,
)


class BudgetPart:
    def budget_overrun(self) -> budgets.Overrun | None:
        return self.ledger.first_overrun(
            {
                "app": (self.settings.budget, None),
                "assistant": (self.settings.assistant_budget, "assistant"),
            }
        )

    def agent_overrun(self, agent: str) -> budgets.Overrun | None:
        """The first cap of this agent's own budget already used up (7.22). None when it has no cap or room."""
        caps = self.agent_budgets.get(agent)
        if caps is None:
            return None
        return self.ledger.overrun_of(f"agent {agent}", caps, datetime.now().astimezone(), by=agent)

    def budget(self) -> dict[str, Any]:
        """Each cap, and the tokens used so far in each window, for the app and the assistant."""
        now = datetime.now().astimezone()
        scopes = {
            "app": (self.settings.budget, None),
            "assistant": (self.settings.assistant_budget, "assistant"),
        }
        used = {
            scope: {w: self.ledger.used(w, now, agent) for w in CAP_WINDOWS}
            for scope, (_caps, agent) in scopes.items()
        }
        caps = {scope: asdict(caps) for scope, (caps, _agent) in scopes.items()}
        # Each agent with its own caps: the caps, and the tokens it has used in each window.
        agents = {
            name: {
                "caps": asdict(agent_caps),
                "used": {w: self.ledger.used(w, now, by=name) for w in CAP_WINDOWS},
            }
            for name, agent_caps in self.agent_budgets.items()
        }
        return {
            "caps": caps,
            "agents": agents,
            "used": used,
            "allowance": self.allowance,
            # Who used what today, so a busy agent is easy to spot.
            "by_agent": self.ledger.by_agent("daily", now),
        }

    def set_agent_budget(self, request: dict[str, Any]) -> dict[str, Any]:
        """Set one agent's token caps (7.22). Zero in every window removes its caps."""
        name = request.get("agent")
        if not isinstance(name, str) or not budgets.AGENT_ID.fullmatch(name):
            raise ValueError('"agent" must name an agent')
        row = request.get("caps")
        if not isinstance(row, dict):
            raise ValueError('"caps" needs five_hour, daily, weekly and monthly caps')
        caps = Caps(**{w: _whole(row.get(w, 0), w) for w in CAP_WINDOWS})
        self.agent_budgets = {
            **{k: v for k, v in self.agent_budgets.items() if k != name},
            **({name: caps} if any(getattr(caps, w) > 0 for w in CAP_WINDOWS) else {}),
        }
        budgets.save_agent_caps(self.storage / budgets.AGENT_CAPS_FILE, self.agent_budgets)
        self.note("setting", agent=name, text="agent token caps changed")
        return self.budget()

    def budget_allow(self) -> dict[str, Any]:
        """Let the next request past a cap through, once."""
        self.allowance = True
        self.note("setting", text="one request allowed past a budget cap")
        return {"allowance": True}

    def network_state(self) -> dict[str, Any]:
        return {"mode": self.settings.network_mode, "modes": list(network.MODES)}
