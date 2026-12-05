"""Share links for one note, on the account's Supabase Storage (14.04).

The note goes to the private bucket `shared-notes` under the user's own folder, and the link is a signed URL that
stops working after the chosen time: 1 hour, 1 day or 7 days. With a password the note is encrypted on this computer
first (AES-GCM, key from the password with scrypt), so the bucket only ever holds ciphertext. The link page on the
website must ask for the password and decrypt; the file format is in `seal` and `open_sealed`.

Signed out, a link is refused by the account (it needs a sign-in). The bucket and its policy are in
supabase/migrations/20261130_shared_notes_bucket.sql, which the project owner applies.
"""

import hashlib
import json
import logging
import os
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from core import safe_write

MIN_PASSWORD = 8
DEFAULT_EXPIRY = "1h"
EXPIRIES = {"1h": 60 * 60, "1d": 24 * 60 * 60, "7d": 7 * 24 * 60 * 60}
MINUTES = {"1h": 60, "1d": 24 * 60, "7d": 7 * 24 * 60}  # the older `minutes` field, still accepted
MAGIC = b"HNOTE2\n"  # starts every encrypted note; plain notes are sent as they are
OLD_MAGIC = b"HNOTE1\n"  # notes encrypted by earlier versions, with a lower cost; still read
SALT_BYTES = 16
NONCE_BYTES = 12
# scrypt cost for each file header. n=2^17 needs 128 MiB, over OpenSSL's default limit, hence maxmem.
SCRYPT_N = {MAGIC: 2**17, OLD_MAGIC: 2**14}
SWEEP_EVERY = (
    60 * 60
)  # seconds between sweeps of expired links (the delivery loop runs one on start, then hourly)
log = logging.getLogger(__name__)
_LEDGER_LOCK = (
    threading.Lock()
)  # the dispatch thread adds links while the delivery loop sweeps them


class Account(Protocol):
    def storage_upload(self, name: str, data: bytes, content_type: str) -> str: ...

    def storage_sign(self, path: str, seconds: int) -> str: ...

    def storage_delete(self, path: str) -> None: ...


@dataclass(frozen=True)
class Link:
    url: str
    expires_in: int
    needs_password: bool
    path: str = ""  # the file's path in the bucket, kept in the local list of shares


def choose_expiry(request: dict[str, Any]) -> str:
    """The chosen expiry as "1h", "1d" or "7d". Accepts `expires`, or the older `minutes` (60, 1440 or 10080)."""
    if "expires" in request:
        choice = request.get("expires")
    elif "minutes" in request:
        choice = next((k for k, v in MINUTES.items() if v == request.get("minutes")), None)
    else:
        choice = DEFAULT_EXPIRY
    if choice not in EXPIRIES:
        raise ValueError('a link lasts 1 hour, 1 day or 7 days ("1h", "1d" or "7d")')
    return str(choice)


def check_password(password: str | None) -> str | None:
    """No password means the note is sent as it is. A password must be at least 8 characters."""
    if password is None or password == "":
        return None
    if not isinstance(password, str):
        raise ValueError('"password" must be text')
    if len(password) < MIN_PASSWORD:
        raise ValueError(f"the password must be at least {MIN_PASSWORD} characters")
    return password


def _key(password: str, salt: bytes, magic: bytes = MAGIC) -> bytes:
    return hashlib.scrypt(
        password.encode(), salt=salt, n=SCRYPT_N[magic], r=8, p=1, maxmem=256 * 1024**2, dklen=32
    )


def seal(text: str, password: str | None) -> tuple[bytes, bool]:
    """The bytes to upload, and whether they are encrypted."""
    if password is None:
        return text.encode("utf-8"), False
    salt, nonce = os.urandom(SALT_BYTES), os.urandom(NONCE_BYTES)
    box = AESGCM(_key(password, salt)).encrypt(nonce, text.encode("utf-8"), MAGIC)
    return MAGIC + salt + nonce + box, True


def open_sealed(blob: bytes, password: str) -> str:
    """Read an encrypted note back. Raises ValueError for a wrong password or a damaged file."""
    magic = blob[: len(MAGIC)]
    if magic not in SCRYPT_N:
        raise ValueError("this note is not encrypted")
    body = blob[len(MAGIC) :]
    salt, nonce, box = (
        body[:SALT_BYTES],
        body[SALT_BYTES : SALT_BYTES + NONCE_BYTES],
        body[SALT_BYTES + NONCE_BYTES :],
    )
    try:
        return AESGCM(_key(password, salt, magic)).decrypt(nonce, box, magic).decode("utf-8")
    except InvalidTag as error:
        raise ValueError("the password is wrong or the note is damaged") from error


def publish(account: Account, text: str, password: str | None, expires: str) -> Link:
    """Upload one note and return its signed link. The account puts the file in the user's own folder."""
    seconds = EXPIRIES[expires]
    data, encrypted = seal(text, password)
    name = f"{uuid.uuid4().hex}.{'hnote' if encrypted else 'md'}"
    path = account.storage_upload(
        name, data, "application/octet-stream" if encrypted else "text/markdown"
    )
    return Link(account.storage_sign(path, seconds), seconds, encrypted, path)


# The local list of shares (what was shared, and when its link ends). A file is deleted from the bucket once its
# link has expired; the list is in the user's storage folder and never holds the note or a password.
def _read(ledger: Path) -> list[dict[str, Any]]:
    if not ledger.exists():
        return []
    return [dict(r) for r in json.loads(ledger.read_text(encoding="utf-8")).get("shares", [])]


def _write(ledger: Path, rows: list[dict[str, Any]]) -> None:
    safe_write.write_text(ledger, json.dumps({"shares": rows}, indent=2))


def remember(ledger: Path, path: str, note: str, expires_at: float) -> str:
    """Add one shared file to the local list; returns its id (the file name in the bucket)."""
    share_id = path.rsplit("/", 1)[-1]
    with _LEDGER_LOCK:
        rows = _read(ledger)
        rows.append({"id": share_id, "path": path, "note": note, "expires_at": expires_at})
        _write(ledger, rows)
    return share_id


def listed(ledger: Path, now: float) -> list[dict[str, Any]]:
    """The shares still on the list: id, note name, when the link ends, and whether it has ended."""
    with _LEDGER_LOCK:
        rows = _read(ledger)
    return [
        {
            "id": r["id"],
            "note": r["note"],
            "expires_at": r["expires_at"],
            "expired": r["expires_at"] <= now,
        }
        for r in rows
    ]


def revoke(ledger: Path, account: Account, share_id: str) -> None:
    """Delete one shared file from the bucket now, so its link stops working, and drop it from the list."""
    with _LEDGER_LOCK:
        rows = _read(ledger)
        row = next((r for r in rows if r["id"] == share_id), None)
        if row is None:
            raise ValueError("That is not a shared link.")
        account.storage_delete(row["path"])
        _write(ledger, [r for r in rows if r["id"] != share_id])


def sweep(ledger: Path, account: Account, now: float) -> int:
    """Delete every shared file whose link has ended. A file that cannot be deleted yet stays on the list and is
    tried again on the next sweep. Returns how many were deleted."""
    with _LEDGER_LOCK:
        rows = _read(ledger)
        due = [r for r in rows if r["expires_at"] <= now]
        gone: set[str] = set()
        for row in due:
            try:
                account.storage_delete(row["path"])
                gone.add(row["id"])
            except ValueError as error:
                log.warning("Could not delete an expired shared note %s: %s", row["id"], error)
        if gone:
            _write(ledger, [r for r in rows if r["id"] not in gone])
    return len(gone)
