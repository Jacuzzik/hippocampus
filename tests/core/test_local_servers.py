"""7.28: the LM Studio and vLLM addresses can be changed, and only on this computer."""

from pathlib import Path

import pytest

import core.session_settings as session_settings
from ai.router import _primary
from core.settings import Settings, load_settings, save_local_server


def test_an_address_is_saved_loaded_and_cleared(tmp_path: Path) -> None:
    path = tmp_path / "settings.toml"
    path.write_text('settings_version = 1\n[ai]\nprovider = "ollama"\n', encoding="utf-8")
    saved = save_local_server("lmstudio", "http://localhost:9999/v1/", path)
    assert saved == {"lmstudio": "http://localhost:9999/v1"}
    assert load_settings(path).local_servers == saved
    assert 'provider = "ollama"' in path.read_text(encoding="utf-8")  # other lines kept
    assert save_local_server("lmstudio", "", path) == {}
    assert load_settings(path).local_servers == {}


def test_other_providers_and_remote_addresses_are_refused(tmp_path: Path) -> None:
    path = tmp_path / "settings.toml"
    with pytest.raises(ValueError, match="not a local server"):
        save_local_server("openrouter", "http://127.0.0.1:1/v1", path)
    with pytest.raises(ValueError, match="on this computer"):
        save_local_server("vllm", "https://example.com/v1", path)
    with pytest.raises(ValueError, match="on this computer"):
        save_local_server("vllm", "http://10.0.0.5:8000/v1", path)
    assert not path.exists()


def test_the_router_uses_the_saved_address() -> None:
    settings = Settings(provider="vllm", local_servers={"vllm": "http://127.0.0.1:8123/v1"})
    provider = _primary(settings, None)
    assert provider is not None
    assert provider.url == "http://127.0.0.1:8123/v1/chat/completions"


def test_the_window_call_saves_and_the_status_check_uses_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import core.__main__ as sidecar

    path = tmp_path / "settings.toml"
    monkeypatch.setattr(session_settings, "SETTINGS_PATH", path)
    session = sidecar.Session(tmp_path, Settings(), emit=lambda e: None)
    seen: list[str] = []

    class _Closed:
        def __enter__(self) -> "_Closed":
            return self

        def __exit__(self, *args: object) -> None:
            return None

    def fake_urlopen(url: str, timeout: float) -> _Closed:
        seen.append(url)
        raise OSError("not running")

    monkeypatch.setattr(session_settings.urllib.request, "urlopen", fake_urlopen)
    result = session.dispatch(
        {
            "method": "set_local_server",
            "provider": "lmstudio",
            "address": "http://127.0.0.1:7777/v1",
        }
    )
    assert result["servers"] == {"lmstudio": "http://127.0.0.1:7777/v1"}
    assert session.settings.local_servers == result["servers"]
    session.dispatch({"method": "local_status"})
    assert "http://127.0.0.1:7777/v1/models" in seen
