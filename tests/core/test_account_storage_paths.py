"""Shared-note files on Storage stay in the signed-in user's own folder: no other folder, no `..`."""

import urllib.request
from pathlib import Path
from typing import Any

import pytest

from core.account import Account


@pytest.fixture
def account(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Account, list[Any]]:
    sent: list[Any] = []

    def fetch(request: urllib.request.Request) -> None:
        sent.append(request)

    one = Account(tmp_path, fetch=fetch, url="https://example.test", key="anon")
    monkeypatch.setattr(Account, "_session", lambda self: ("token", "user_1"))
    return one, sent


def test_an_upload_lands_in_the_users_folder(account: tuple[Account, list[Any]]) -> None:
    one, sent = account
    assert one.storage_upload("3f9c.hnote", b"x", "application/octet-stream") == "user_1/3f9c.hnote"
    assert sent[0].full_url.endswith("/storage/v1/object/shared-notes/user_1/3f9c.hnote")


@pytest.mark.parametrize("name", ["..", "../other.md", "a/b.md", "x.exe", "", "user_2/x.md"])
def test_an_upload_name_must_be_one_plain_file(
    account: tuple[Account, list[Any]], name: str
) -> None:
    one, sent = account
    with pytest.raises(ValueError, match="not a file name"):
        one.storage_upload(name, b"x", "text/markdown")
    assert sent == []


@pytest.mark.parametrize(
    "path",
    [
        "user_2/3f9c.hnote",
        "user_1/../user_2/3f9c.hnote",
        "user_1/../3f9c.hnote",
        "user_1/sub/x.md",
        "user_1/",
        "",
    ],
)
def test_delete_and_sign_refuse_paths_outside_the_folder(
    account: tuple[Account, list[Any]], path: str
) -> None:
    one, sent = account
    with pytest.raises(ValueError, match="not a shared file"):
        one.storage_delete(path)
    with pytest.raises(ValueError, match="not a shared file"):
        one.storage_sign(path, 3600)
    assert sent == []
