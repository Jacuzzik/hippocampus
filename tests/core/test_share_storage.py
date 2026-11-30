"""Share links on the account's Storage (14.04): encryption, expiry choices, and the upload and signed link, against
a stand-in service. Nothing here touches the network or the keychain."""

import json
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from core import account, share
from tests.core.test_user_account import FakeService, chain, make, sign_in  # noqa: F401 (fixture)

pytestmark = pytest.mark.usefixtures("chain")


class FakeStorage(FakeService):
    """The notes bucket: uploads are kept, and a signed link answers with a token."""

    def __init__(self) -> None:
        super().__init__()
        self.uploads: dict[str, tuple[bytes, str]] = {}
        self.signs: list[tuple[str, int]] = []
        self.deleted: list[str] = []

    def __call__(self, request: urllib.request.Request) -> Any:  # noqa: ANN401
        url = request.full_url
        if "/storage/v1/" not in url:
            return super().__call__(request)
        if self.offline:
            raise account.Offline("no network")
        assert request.get_header("Authorization", "").startswith("Bearer a")
        if request.get_method() == "DELETE":
            self.deleted.append(url.split("/object/shared-notes/")[1])
            return {"message": "Successfully deleted"}
        if "/object/sign/shared-notes/" in url:
            path = url.split("/object/sign/shared-notes/")[1]
            self.signs.append((path, json.loads(request.data or b"{}")["expiresIn"]))
            return {"signedURL": f"/object/sign/shared-notes/{path}?token=t0k"}
        path = url.split("/object/shared-notes/")[1]
        self.uploads[path] = (request.data or b"", request.get_header("Content-type", ""))
        return {"Key": f"shared-notes/{path}"}


def test_an_encrypted_note_opens_only_with_its_password() -> None:
    blob, encrypted = share.seal("# Plan\nsecret", "long enough")
    assert encrypted and blob.startswith(share.MAGIC) and b"secret" not in blob
    assert share.open_sealed(blob, "long enough") == "# Plan\nsecret"
    with pytest.raises(ValueError, match="wrong"):
        share.open_sealed(blob, "not the password")


def test_a_note_without_a_password_is_sent_as_it_is() -> None:
    blob, encrypted = share.seal("# Plan", None)
    assert not encrypted and blob == b"# Plan"


def test_expiry_is_one_hour_one_day_or_seven_days_and_passwords_are_checked() -> None:
    assert share.choose_expiry({}) == "1h"
    assert share.choose_expiry({"expires": "7d"}) == "7d"
    assert share.choose_expiry({"minutes": 1440}) == "1d"
    with pytest.raises(ValueError, match="1 hour, 1 day or 7 days"):
        share.choose_expiry({"expires": "2h"})
    with pytest.raises(ValueError, match="1 hour, 1 day or 7 days"):
        share.choose_expiry({"minutes": 5})
    assert share.check_password(None) is None and share.check_password("") is None
    with pytest.raises(ValueError, match="at least 8"):
        share.check_password("short")
    with pytest.raises(ValueError, match="must be text"):
        share.check_password(5)  # type: ignore[arg-type]


def test_a_shared_note_is_uploaded_to_the_users_folder_and_gets_a_signed_link(
    tmp_path: Path,
) -> None:
    acct, _ = make(tmp_path)
    service = FakeStorage()
    acct.fetch = service
    sign_in(acct, service)
    made = share.publish(acct, "# Plan\nsecret", "long enough", "1d")
    ((path, (data, kind)),) = service.uploads.items()
    assert path.startswith("user-ada/") and path.endswith(".hnote")
    assert kind == "application/octet-stream" and b"secret" not in data
    assert service.signs == [(path, 86400)]
    assert made == share.Link(
        f"{acct.url}/storage/v1/object/sign/shared-notes/{path}?token=t0k", 86400, True, path
    )


def test_a_plain_share_is_uploaded_as_markdown(tmp_path: Path) -> None:
    acct, _ = make(tmp_path)
    service = FakeStorage()
    acct.fetch = service
    sign_in(acct, service)
    made = share.publish(acct, "# Plan", None, "7d")
    ((path, (data, kind)),) = service.uploads.items()
    assert path.endswith(".md") and data == b"# Plan" and kind == "text/markdown"
    assert made.needs_password is False and made.expires_in == 7 * 86400


def _shared_account(tmp_path: Path) -> tuple[Any, FakeStorage, Path]:
    acct, _ = make(tmp_path)
    service = FakeStorage()
    acct.fetch = service
    sign_in(acct, service)
    return acct, service, tmp_path / "shared-notes.json"


def test_an_expired_share_is_deleted_from_the_bucket_and_the_rest_are_kept(tmp_path: Path) -> None:
    acct, service, ledger = _shared_account(tmp_path)
    share.remember(ledger, "user-ada/old.md", "Old", 100.0)
    share.remember(ledger, "user-ada/new.md", "New", 10_000.0)
    assert share.sweep(ledger, acct, now=500.0) == 1
    assert service.deleted == ["user-ada/old.md"]
    assert [(r["id"], r["expired"]) for r in share.listed(ledger, 500.0)] == [("new.md", False)]


def test_a_share_that_cannot_be_deleted_stays_listed_until_a_later_sweep(tmp_path: Path) -> None:
    acct, service, ledger = _shared_account(tmp_path)
    share.remember(ledger, "user-ada/old.md", "Old", 100.0)
    service.offline = True
    assert share.sweep(ledger, acct, now=500.0) == 0
    assert [r["id"] for r in share.listed(ledger, 500.0)] == ["old.md"]
    service.offline = False
    assert share.sweep(ledger, acct, now=500.0) == 1 and share.listed(ledger, 500.0) == []


def test_a_signed_out_account_keeps_the_list_and_deletes_nothing(tmp_path: Path) -> None:
    acct, _ = make(tmp_path)
    service = FakeStorage()
    acct.fetch = service
    ledger = tmp_path / "shared-notes.json"
    share.remember(ledger, "user-ada/old.md", "Old", 100.0)
    assert share.sweep(ledger, acct, now=500.0) == 0
    assert service.deleted == [] and len(share.listed(ledger, 500.0)) == 1


def test_nothing_is_sent_while_no_link_has_ended(tmp_path: Path) -> None:
    acct, service, ledger = _shared_account(tmp_path)
    share.remember(ledger, "user-ada/new.md", "New", 10_000.0)
    service.offline = True  # any call to the account would fail here
    assert share.sweep(ledger, acct, now=500.0) == 0


def test_revoke_deletes_now_and_refuses_an_unknown_link(tmp_path: Path) -> None:
    acct, service, ledger = _shared_account(tmp_path)
    share.remember(ledger, "user-ada/new.md", "New", 10_000.0)
    with pytest.raises(ValueError, match="not a shared link"):
        share.revoke(ledger, acct, "missing.md")
    share.revoke(ledger, acct, "new.md")
    assert service.deleted == ["user-ada/new.md"] and share.listed(ledger, 500.0) == []
