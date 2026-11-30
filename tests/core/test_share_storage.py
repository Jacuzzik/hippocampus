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

    def __call__(self, request: urllib.request.Request) -> Any:  # noqa: ANN401
        url = request.full_url
        if "/storage/v1/" not in url:
            return super().__call__(request)
        if self.offline:
            raise account.Offline("no network")
        assert request.get_header("Authorization", "").startswith("Bearer a")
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
        f"{acct.url}/storage/v1/object/sign/shared-notes/{path}?token=t0k", 86400, True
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
