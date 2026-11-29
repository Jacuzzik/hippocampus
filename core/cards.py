"""Owner cards: small UI cards the main agent fills for the owner.

Each card is one JSON file in the app's storage folder, owned by the card. The file records
which agent made it, but it is never tied to that agent's life: removing an agent leaves its
cards in place. A locked card refuses changes from agents; only the owner can edit or unlock it.
"""

from __future__ import annotations

import json
import logging
import uuid
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

TITLE_MAX = 200
BODY_MAX = 10_000
STATUSES = ("todo", "doing", "blocked", "done")


class CardStore:
    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def list(self) -> list[dict[str, Any]]:
        if not self.folder.is_dir():
            return []
        cards = []
        for path in sorted(self.folder.glob("*.json")):
            try:
                cards.append(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                log.exception("skipping unreadable card file %s", path)
        return cards

    def create(self, title: object, body: object, by: object) -> dict[str, Any]:
        card = {
            "id": uuid.uuid4().hex,
            "title": _text(title, "title", TITLE_MAX),
            "body": _text(body, "body", BODY_MAX),
            "locked": False,
            "created_by": _text(by, "by", TITLE_MAX) if by else "owner",
            "status": "todo",
            "depends_on": [],
        }
        self._write(card)
        return card

    def update(self, card_id: object, changes: dict[str, Any], by: object) -> dict[str, Any]:
        card = self._read(card_id)
        if "locked" in changes:
            if by != "owner":
                raise ValueError("only the owner can lock or unlock a card")
            if not isinstance(changes["locked"], bool):
                raise ValueError('"locked" must be true or false')
            card["locked"] = changes["locked"]
        elif card["locked"] and by != "owner":
            raise ValueError("the card is locked")
        if "title" in changes:
            card["title"] = _text(changes["title"], "title", TITLE_MAX)
        if "body" in changes:
            card["body"] = _text(changes["body"], "body", BODY_MAX)
        if "depends_on" in changes:
            card["depends_on"] = self._deps(card, changes["depends_on"])
        if "status" in changes:
            card["status"] = self._status(card, changes["status"])
        self._write(card)
        return card

    def _deps(self, card: dict[str, Any], value: object) -> list[str]:
        """The cards this one waits on. Each must exist, and none may lead back to this card."""
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise ValueError('"depends_on" must be a list of card ids')
        deps = list(dict.fromkeys(value))
        for dep in deps:
            if dep == card["id"]:
                raise ValueError("a card cannot wait on itself")
            if card["id"] in self._reach(dep):
                raise ValueError(f"waiting on {dep} would make a loop")
        for dep in deps:
            self._read(dep)  # raises when the card does not exist
        return deps

    def _reach(self, card_id: str) -> set[str]:
        """Every card that card_id waits on, directly or through others."""
        seen: set[str] = set()
        todo = [card_id]
        while todo:
            current = todo.pop()
            if current in seen:
                continue
            seen.add(current)
            if self._exists(current):
                todo.extend(self._read(current).get("depends_on", []))
        return seen

    def _status(self, card: dict[str, Any], value: object) -> str:
        """A card moves to "doing" only when every card it waits on is done."""
        if value not in STATUSES:
            raise ValueError(f'"status" must be one of: {", ".join(STATUSES)}')
        if value == "doing":
            open_deps = [
                dep
                for dep in card.get("depends_on", [])
                if self._read(dep).get("status", "todo") != "done"
            ]
            if open_deps:
                raise ValueError(f"waits on open cards: {', '.join(open_deps)}")
        return str(value)

    def _exists(self, card_id: str) -> bool:
        return (self.folder / f"{card_id}.json").is_file()

    def set_fields(self, card_id: object, **fields: str) -> dict[str, Any]:
        """Set app-kept fields (the note a card came from, its own note page). Not for agents."""
        card = self._read(card_id)
        card.update(fields)
        self._write(card)
        return card

    def _read(self, card_id: object) -> dict[str, Any]:
        if not isinstance(card_id, str) or not card_id.isalnum():
            raise ValueError('"id" must name a card')
        path = self.folder / f"{card_id}.json"
        if not path.is_file():
            raise ValueError(f"no card with id {card_id}")
        return json.loads(path.read_text(encoding="utf-8"))

    def _write(self, card: dict[str, Any]) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self.folder / f"{card['id']}.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(card, indent=2), encoding="utf-8")
        tmp.replace(path)


def _text(value: object, name: str, limit: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'"{name}" needs a non-empty text')
    if len(value) > limit:
        raise ValueError(f'"{name}" is longer than {limit} characters')
    return value
