import asyncio
from typing import Any

import keyring
import pytest
from keyring.errors import KeyringError

from ai import keys
from ai.providers.base import ProviderError, Reply
from ai.router import Router, build_router, model_name, primary_ready
from core.settings import Settings


class Fake:
    def __init__(self, name: str, reply: Reply | None = None, error: str | None = None) -> None:
        self.name = name
        self.reply = reply or Reply(text=f"from {name}")
        self.error = error
        self.calls = 0

    async def chat(self, messages: list[dict[str, Any]], tools: list[Any]) -> Reply:
        self.calls += 1
        if self.error:
            raise ProviderError(self.error)
        return self.reply


def ask(router: Router) -> str:
    return asyncio.run(router.chat([{"role": "user", "content": "hi"}], [])).text


def test_no_key_uses_ollama() -> None:
    claude, ollama = Fake("claude"), Fake("ollama")
    assert ask(Router(None, ollama)) == "from ollama"
    assert claude.calls == 0


def test_key_uses_claude_and_falls_back_when_it_fails() -> None:
    ollama = Fake("ollama")
    assert ask(Router(Fake("claude"), ollama)) == "from claude"
    assert ask(Router(Fake("claude", error="offline"), ollama)) == "from ollama"


def test_both_failing_names_both() -> None:
    router = Router(Fake("claude", error="HTTP 500"), Fake("ollama", error="not running"))
    with pytest.raises(ProviderError, match="claude failed: HTTP 500.*ollama failed: not running"):
        ask(router)


def test_no_model_set_up_and_no_ollama_names_the_one_missing_thing() -> None:
    router = Router(None, Fake("ollama", error="not running"))
    with pytest.raises(ProviderError, match="No Claude login or key is set up.*ollama failed"):
        ask(router)


def test_primary_ready_follows_the_login_or_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("ai.router.cli_ready", lambda: False)
    settings = Settings()
    assert primary_ready(settings, None) is False
    assert primary_ready(settings, "k") is True


def test_build_router_picks_claude_only_with_a_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("ai.router.cli_ready", lambda: False)  # the CLI would count as a key
    settings = Settings()
    assert build_router(settings, None).primary is None
    assert build_router(settings, "k").primary is not None


def test_the_claude_login_is_used_before_a_saved_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("ai.router.cli_ready", lambda: True)
    assert type(build_router(Settings(), "k").primary).__name__ == "ClaudeCliProvider"
    monkeypatch.setattr("ai.router.cli_ready", lambda: False)
    primary = build_router(Settings(), "k").primary
    assert primary is not None and primary.name == "claude"
    assert type(primary).__name__ == "ClaudeProvider"


@pytest.mark.parametrize(
    ("provider", "text"),
    [
        ("openai", "Add an OpenAI key in Settings"),
        ("gemini", "Add a Google Gemini key in Settings"),
        ("openrouter", "Add an OpenRouter key in Settings"),
        ("claude", "Add an Anthropic key in Settings"),
    ],
)
def test_a_provider_with_no_saved_key_says_so_and_never_crashes(
    monkeypatch: pytest.MonkeyPatch, provider: str, text: str
) -> None:
    monkeypatch.setattr("ai.router.cli_ready", lambda: False)
    monkeypatch.setattr("ai.router.get_key", lambda name: None)
    router = build_router(Settings(provider=provider), None)
    assert router.primary is None
    with pytest.raises(ProviderError, match=f"{text}; ollama failed"):
        asyncio.run(Router(None, Fake("ollama", error="not running"), router.notice).chat([], []))
    assert ask(Router(None, Fake("ollama"), router.notice)) == "from ollama"


def test_model_name_is_the_one_replies_come_from(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("ai.router.cli_ready", lambda: False)  # the CLI would count as a key
    settings = Settings()
    assert model_name(settings, None) == settings.ollama_model
    assert model_name(settings, "k") == settings.claude_model


class MemoryKeyring:
    def __init__(self) -> None:
        self.store: dict[tuple[str, str], str] = {}

    def set(self, service: str, account: str, value: str) -> None:
        self.store[(service, account)] = value

    def get(self, service: str, account: str) -> str | None:
        return self.store.get((service, account))

    def delete(self, service: str, account: str) -> None:
        if (service, account) not in self.store:
            raise keyring.errors.PasswordDeleteError("missing")
        del self.store[(service, account)]


def test_key_round_trip_through_the_keychain(monkeypatch: pytest.MonkeyPatch) -> None:
    memory = MemoryKeyring()
    monkeypatch.setattr(keys.keyring, "set_password", memory.set)
    monkeypatch.setattr(keys.keyring, "get_password", memory.get)
    monkeypatch.setattr(keys.keyring, "delete_password", memory.delete)
    assert keys.get_api_key() is None
    keys.set_api_key("sk-test")
    assert keys.get_api_key() == "sk-test"
    keys.clear_api_key()
    keys.clear_api_key()  # clearing twice is fine
    assert keys.get_api_key() is None


def test_keychain_failure_means_no_key(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(service: str, account: str) -> None:
        raise KeyringError("no backend")

    monkeypatch.setattr(keys.keyring, "get_password", broken)
    assert keys.get_api_key() is None


def test_build_router_uses_the_chosen_preset_with_its_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "ai.router.get_key", lambda provider: "gsk-k" if provider == "groq" else None
    )
    router = build_router(Settings(provider="groq", provider_model="llama-3.1-8b-instant"), None)
    assert router.primary is not None
    assert router.primary.name == "groq"
    assert router.primary.model == "llama-3.1-8b-instant"


def test_chosen_preset_without_a_key_falls_back_to_ollama(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("ai.router.get_key", lambda provider: None)
    assert build_router(Settings(provider="openai"), None).primary is None


def test_local_preset_needs_no_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("ai.router.get_key", lambda provider: None)
    router = build_router(Settings(provider="lmstudio", provider_model="qwen2.5-3b"), None)
    assert router.primary is not None and router.primary.model == "qwen2.5-3b"
