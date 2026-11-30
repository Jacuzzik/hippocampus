from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from ai import network
from fixtures.make_sample_vault import generate


@pytest.fixture
def sample_vault(tmp_path: Path) -> tuple[Path, dict[str, Any]]:
    vault = tmp_path / "vault"
    return vault, generate(vault)


@pytest.fixture
def storage(tmp_path: Path) -> Path:
    return tmp_path / "storage"


@pytest.fixture(autouse=True)
def network_open() -> Iterator[None]:
    """Provider tests reach the HTTP helper. The network switch tests set their own mode."""
    network.set_mode("open")
    yield
    network.set_mode("off")


@pytest.fixture(autouse=True)
def own_hive(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Every test gets its own hive folder. Without this a Session reads and writes the real
    ~/.hippocampus/hive, so a test could send messages to the user's running agents."""
    from core import __main__ as sidecar
    from core import settings

    hive = tmp_path / "hive-home" / "hive"
    # A backend started as a separate process by a test reads the folder from the environment.
    monkeypatch.setenv("HIPPOCAMPUS_HIVE", str(hive))
    monkeypatch.setattr(settings, "HIVE_DIR", hive)
    monkeypatch.setattr(sidecar, "HIVE_DIR", hive)
    return hive


# The repo's own config/settings.toml must not change while the suite runs: every test that saves
# settings points at a temp file. This compares the file before and after, and fails the run if it changed.
_REPO_SETTINGS = Path(__file__).resolve().parent.parent / "config" / "settings.toml"
_repo_settings_before: bytes | None = None


def pytest_sessionstart(session: pytest.Session) -> None:
    global _repo_settings_before
    _repo_settings_before = _REPO_SETTINGS.read_bytes() if _REPO_SETTINGS.is_file() else None


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    after = _REPO_SETTINGS.read_bytes() if _REPO_SETTINGS.is_file() else None
    if after != _repo_settings_before:
        print(
            f"\nFAILED: the suite changed {_REPO_SETTINGS}; a test saved settings to the real config."
        )
        session.exitstatus = 1
