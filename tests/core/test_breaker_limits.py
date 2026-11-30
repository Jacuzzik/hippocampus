"""The circuit breaker's monthly token marks are settings: read from the file, validated, and used."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from core import breaker
from core.settings import SCHEMA_KEYS, load_settings, save_number

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)


def _file(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "config" / "settings.toml"
    path.parent.mkdir(exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_the_defaults_are_ten_and_twenty_million(tmp_path: Path) -> None:
    settings = load_settings(_file(tmp_path, ""))
    assert (settings.breaker_tokens_warn, settings.breaker_tokens_stop) == (10_000_000, 20_000_000)
    assert {"breaker.tokens_warn", "breaker.tokens_stop"} <= SCHEMA_KEYS


def test_the_file_sets_the_marks(tmp_path: Path) -> None:
    path = _file(tmp_path, "[breaker]\ntokens_warn = 5000\ntokens_stop = 9000\n")
    settings = load_settings(path)
    assert (settings.breaker_tokens_warn, settings.breaker_tokens_stop) == (5000, 9000)


@pytest.mark.parametrize(
    "text",
    [
        "[breaker]\ntokens_warn = 9000\ntokens_stop = 9000\n",  # stop must be above warn
        "[breaker]\ntokens_warn = 9000\ntokens_stop = 100\n",
        "[breaker]\ntokens_warn = 0\n",  # positive only
        "[breaker]\ntokens_stop = -5\n",
        '[breaker]\ntokens_warn = "10"\n',
    ],
)
def test_a_bad_mark_in_the_file_is_an_error(tmp_path: Path, text: str) -> None:
    with pytest.raises(ValueError):
        load_settings(_file(tmp_path, text))


def test_a_saved_mark_keeps_the_rest_of_the_file(tmp_path: Path) -> None:
    path = _file(tmp_path, '[ai]\nprovider = "claude"\n')
    save_number("breaker.tokens_warn", 7_000_000, path)
    save_number("breaker.tokens_stop", 8_000_000, path)
    settings = load_settings(path)
    assert (settings.breaker_tokens_warn, settings.breaker_tokens_stop) == (7_000_000, 8_000_000)
    assert settings.provider == "claude"


def test_assess_uses_the_marks_it_is_given() -> None:
    warned = breaker.assess(
        "a", [], None, [], NOW, tokens=6_000, token_warn=5_000, token_trip=9_000
    )
    assert warned["level"] == "warn"
    tripped = breaker.assess(
        "a", [], None, [], NOW, tokens=9_000, token_warn=5_000, token_trip=9_000
    )
    assert tripped["level"] == "tripped"
    quiet = breaker.assess("a", [], None, [], NOW, tokens=6_000)  # the 10M default
    assert quiet["level"] == "healthy"
