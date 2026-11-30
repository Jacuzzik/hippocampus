"""Records the app keeps on this computer: the crash list, the backend log and the saved webhooks."""

from datetime import datetime
from pathlib import Path
from typing import Any

from core import (
    activity as journal,
)
from core import (
    app_log,
    crash_log,
    exports,
    inbox,
    webhooks,
)

EXPORT_ROWS = 5000


class RecordsPart:
    def crashes(self) -> dict[str, Any]:
        """The newest error records kept on disk (UI errors and unhandled backend thread errors)."""
        return {"crashes": crash_log.recent(self.storage)}

    def record_crash(self, request: dict[str, Any]) -> dict[str, Any]:
        crash_log.record(
            self.storage, request.get("source"), request.get("message"), request.get("at")
        )
        return {"ok": True}

    def clear_crashes(self) -> dict[str, Any]:
        crash_log.clear(self.storage)
        return self.crashes()

    def logs(self, request: dict[str, Any]) -> dict[str, Any]:
        """The newest lines of the backend log file, for Settings > Advanced. Keys are masked when written."""
        limit = request.get("limit", 200)
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise ValueError("limit must be a whole number")
        return {"path": str(app_log.path(self.storage)), "lines": app_log.tail(self.storage, limit)}

    def save_export(self, request: dict[str, Any]) -> dict[str, Any]:
        """Save a text the window made (the graph as a picture) into the exports folder."""
        path = exports.save_text(self.storage, request.get("name"), request.get("text"))
        return {"path": str(path)}

    def export_activity(self, request: dict[str, Any]) -> dict[str, Any]:
        """Save the activity log, with the same kind, date and agent filters as `activity`, as a
        Markdown table in the exports folder. The log is only read."""
        kind = request.get("kind")
        if kind is not None and kind not in journal.KINDS:
            raise ValueError(f"kind must be one of: {', '.join(journal.KINDS)}")
        dates = {}
        for key in ("since", "until"):
            value = request.get(key)
            if value is not None:
                try:
                    datetime.strptime(str(value), "%Y-%m-%d")
                except ValueError:
                    raise ValueError(f'"{key}" must be a date like 2026-11-21') from None
                dates[key] = str(value)
        agent = request.get("agent")
        rows = journal.read(
            self.storage,
            kind,
            EXPORT_ROWS,
            agent=str(agent) if agent else None,
            **dates,
        )
        if not rows:
            raise ValueError("there are no activity rows to export")
        lines = ["| When | Kind | Agent | What |", "| --- | --- | --- | --- |"]
        for row in rows:
            what = str(row.get("text") or row.get("tool") or row.get("name") or "")
            cells = [row.get("ts", ""), row.get("kind", ""), row.get("agent", ""), what]
            lines.append("| " + " | ".join(_cell(c) for c in cells) + " |")
        path = exports.save_text(self.storage, "activity-log.md", "\n".join(lines) + "\n")
        return {"path": str(path), "rows": len(rows)}

    def export_notes(self) -> dict[str, Any]:
        """Zip every note of the open vault into the exports folder. The vault is only read."""
        vault = self.settings.vault
        if vault is None or not Path(vault).is_dir():
            raise ValueError("no vault is open")
        path, count = exports.zip_notes(self.storage, Path(vault))
        self.note("setting", text=f"{count} notes exported to {path.name}")
        return {"path": str(path), "notes": count}

    def webhooks_state(self) -> dict[str, Any]:
        return {"webhooks": webhooks.load(self.webhooks_path)}

    def save_webhook(self, request: dict[str, Any]) -> dict[str, Any]:
        hooks = webhooks.add(
            webhooks.load(self.webhooks_path),
            request.get("name"),
            request.get("kind"),
            request.get("agent", ""),
        )
        webhooks.save(self.webhooks_path, hooks)
        return self.webhooks_state()

    def delete_webhook(self, request: dict[str, Any]) -> dict[str, Any]:
        hook_id = request.get("id")
        if not isinstance(hook_id, str):
            raise ValueError('"delete_webhook" needs an "id"')
        kept = webhooks.remove(webhooks.load(self.webhooks_path), hook_id)
        webhooks.save(self.webhooks_path, kept)
        return self.webhooks_state()

    def run_webhook(self, request: dict[str, Any]) -> dict[str, Any]:
        if request.get("approve") is not True:
            raise ValueError("running a webhook needs the user's approval")
        hook = webhooks.find(webhooks.load(self.webhooks_path), request.get("id"))
        kinds = {"link_check": self._link_check}
        run = kinds.get(hook.get("kind"))
        if run is None:
            raise ValueError(
                f"This webhook has the kind {hook.get('kind')!r}, which this app cannot run. "
                f"It can run: {', '.join(kinds)}."
            )
        result = run()
        self.note("approval", tool="run_webhook", tier="act", approved=True, by="card")
        self.note("handoff", text=result)
        agent = hook.get("agent")
        if agent:
            # 7.26: the result goes to the agent the webhook is tied to, as a message in its inbox.
            inbox.send(
                self.hive_path,
                "webhook",
                str(agent),
                f"[webhook] {hook.get('name')}",
                result,
            )
        return {"result": result}

    @property
    def webhooks_path(self) -> Path:
        return self.storage / "webhooks.json"


def _cell(value: object) -> str:
    """One Markdown table cell: no line breaks, and a pipe is escaped so it cannot split the row."""
    return str(value).replace("\r", " ").replace("\n", " ").replace("|", "\\|")
