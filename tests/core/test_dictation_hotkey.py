"""The dictation hotkey is saved in the app's extras and read back; a bad one is refused in plain words (7.27)."""

from pathlib import Path

import pytest

from core import __main__ as sidecar
from core import dictation
from core.settings import Settings


def session_at(storage: Path) -> sidecar.Session:
    return sidecar.Session(storage, Settings(), emit=lambda e: None)


@pytest.mark.parametrize(
    ("typed", "saved"),
    [
        ("Ctrl+Alt+Space", "Ctrl+Alt+Space"),
        ("alt+control+space", "Ctrl+Alt+Space"),
        ("Control+Shift+d", "Ctrl+Shift+D"),
        ("ctrl+shift+win+F5", "Ctrl+Shift+Super+F5"),
    ],
)
def test_a_usable_hotkey_is_saved_in_one_form(typed: str, saved: str) -> None:
    assert dictation.check_hotkey(typed) == saved


@pytest.mark.parametrize(
    ("typed", "words"),
    [
        ("", "empty"),
        ("Space", "at least one modifier"),
        ("Ctrl+", "at least one modifier"),
        ("Ctrl+Ctrl+X", "named twice"),
        ("Ctrl+Hyper+X", "not a modifier"),
        ("Ctrl+Alt", "must be a key, not a modifier"),
    ],
)
def test_a_bad_hotkey_is_refused_in_plain_words(typed: str, words: str) -> None:
    with pytest.raises(ValueError, match=words):
        dictation.check_hotkey(typed)


def test_the_default_hotkey_is_the_one_the_window_registers(tmp_path: Path) -> None:
    session = session_at(tmp_path)
    assert session.dispatch({"method": "dictation_state"})["hotkey"] == "Ctrl+Alt+Space"


def test_dictation_set_saves_the_hotkey_and_keeps_it_when_not_sent(tmp_path: Path) -> None:
    session = session_at(tmp_path)
    saved = session.dispatch({"method": "dictation_set", "mode": "copy", "hotkey": "ctrl+shift+k"})
    assert saved["hotkey"] == "Ctrl+Shift+K"
    again = session.dispatch({"method": "dictation_set", "mode": "type"})
    assert again["hotkey"] == "Ctrl+Shift+K"
    assert again["mode"] == "type"
    with pytest.raises(ValueError, match="at least one modifier"):
        session.dispatch({"method": "dictation_set", "hotkey": "K"})
    assert session.dispatch({"method": "dictation_state"})["hotkey"] == "Ctrl+Shift+K"
