"""Share links for one note, on the account's Supabase Storage (14.04).

The note goes to the private bucket `shared-notes` under the user's own folder, and the link is a signed URL that
stops working after the chosen time: 1 hour, 1 day or 7 days. With a password the note is encrypted on this computer
first (AES-GCM, key from the password with scrypt), so the bucket only ever holds ciphertext. The link page on the
website must ask for the password and decrypt; the file format is in `seal` and `open_sealed`.

Signed out, a link is refused by the account (it needs a sign-in). The bucket and its policy are in
supabase/migrations/20261130_shared_notes_bucket.sql, which the project owner applies.
"""

import hashlib
import os
import uuid
from dataclasses import dataclass
from typing import Any, Protocol

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MIN_PASSWORD = 8
DEFAULT_EXPIRY = "1h"
EXPIRIES = {"1h": 60 * 60, "1d": 24 * 60 * 60, "7d": 7 * 24 * 60 * 60}
MINUTES = {"1h": 60, "1d": 24 * 60, "7d": 7 * 24 * 60}  # the older `minutes` field, still accepted
MAGIC = b"HNOTE1\n"  # starts every encrypted note; plain notes are sent as they are
SALT_BYTES = 16
NONCE_BYTES = 12
SCRYPT = {"n": 2**14, "r": 8, "p": 1}


class Account(Protocol):
    def storage_upload(self, name: str, data: bytes, content_type: str) -> str: ...

    def storage_sign(self, path: str, seconds: int) -> str: ...


@dataclass(frozen=True)
class Link:
    url: str
    expires_in: int
    needs_password: bool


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


def _key(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, dklen=32, **SCRYPT)


def seal(text: str, password: str | None) -> tuple[bytes, bool]:
    """The bytes to upload, and whether they are encrypted."""
    if password is None:
        return text.encode("utf-8"), False
    salt, nonce = os.urandom(SALT_BYTES), os.urandom(NONCE_BYTES)
    box = AESGCM(_key(password, salt)).encrypt(nonce, text.encode("utf-8"), MAGIC)
    return MAGIC + salt + nonce + box, True


def open_sealed(blob: bytes, password: str) -> str:
    """Read an encrypted note back. Raises ValueError for a wrong password or a damaged file."""
    if not blob.startswith(MAGIC):
        raise ValueError("this note is not encrypted")
    body = blob[len(MAGIC) :]
    salt, nonce, box = (
        body[:SALT_BYTES],
        body[SALT_BYTES : SALT_BYTES + NONCE_BYTES],
        body[SALT_BYTES + NONCE_BYTES :],
    )
    try:
        return AESGCM(_key(password, salt)).decrypt(nonce, box, MAGIC).decode("utf-8")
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
    return Link(account.storage_sign(path, seconds), seconds, encrypted)
