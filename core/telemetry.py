"""Optional local telemetry (7.31). Off by default; when the user turns it on, events are appended
to one file in the app's storage folder, telemetry.jsonl. Nothing is sent anywhere: no network call
is made from here, and the file leaves the machine only if the user copies it.

An event is a name, the time and a few plain values (a stage, a count, a reason kind). Callers never
pass text the user wrote, file paths, keys or note contents.
"""

import json
from datetime import UTC, datetime
from pathlib import Path

FILE = "telemetry.jsonl"
WHAT = (
    "Events are kept only in telemetry.jsonl in the app's storage folder. Each line is the time,"
    " an event name and a few plain values such as a breaker stage or a count. Nothing is sent"
    " anywhere, and no note, message, key or file path is recorded."
)


def path(storage: Path) -> Path:
    return storage / FILE


def record(storage: Path, enabled: bool, event: str, **values: str | int | float | bool) -> bool:
    """Append one event when telemetry is on. Returns whether a line was written."""
    if not enabled:
        return False
    row = {"at": datetime.now(UTC).isoformat(timespec="seconds"), "event": event, **values}
    storage.mkdir(parents=True, exist_ok=True)
    with path(storage).open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, separators=(",", ":")) + "\n")
    return True
