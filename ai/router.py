"""Picks the model per reply: Claude when a key is set; Ollama otherwise, or when Claude fails."""

import logging
from typing import Any

from ai.keys import get_key, missing_key_text
from ai.providers.base import Provider, ProviderError, Reply, ToolSpec
from ai.providers.claude import ClaudeProvider
from ai.providers.claude_cli import ClaudeCliProvider, cli_ready
from ai.providers.ollama import OllamaProvider
from ai.providers.openai_compat import PRESETS, OpenAICompatProvider
from core.settings import Settings

logger = logging.getLogger("hippocampus.ai")


NO_PRIMARY = (
    "No Claude login or key is set up (Settings, Models and keys) and no other provider is ready; "
)


class Router:
    def __init__(
        self, primary: Provider | None, fallback: Provider, notice: str | None = None
    ) -> None:
        self.primary = primary
        self.fallback = fallback
        # Why there is no primary, when a key is missing: named in the error if Ollama cannot answer either.
        self.notice = notice

    async def chat(self, messages: list[dict[str, Any]], tools: list[ToolSpec]) -> Reply:
        failure = ""
        if self.primary is None:
            failure = f"{self.notice}; " if self.notice else NO_PRIMARY
        else:
            try:
                return await self.primary.chat(messages, tools)
            except ProviderError as exc:
                failure = f"{self.primary.name} failed: {exc}; "
                logger.warning("%s", failure.rstrip("; "))
        try:
            return await self.fallback.chat(messages, tools)
        except ProviderError as exc:
            raise ProviderError(f"{failure}{self.fallback.name} failed: {exc}") from exc


def primary_ready(settings: Settings, api_key: str | None) -> bool:
    """Whether a cloud or CLI model is set up; false means replies depend on Ollama running."""
    if settings.provider != "claude" and settings.provider not in PRESETS:
        return False  # terminal-only providers (Codex, Gemini CLI) have no chat path here
    return _primary(settings, api_key) is not None


def model_name(settings: Settings, api_key: str | None) -> str:
    """The model that answers now: the primary's, or Ollama's when no primary is ready."""
    if settings.provider == "claude":
        return settings.claude_model if (api_key or cli_ready()) else settings.ollama_model
    # Terminal-only providers (Codex, Gemini CLI, Antigravity) have no API preset: their model is the saved one.
    if settings.provider not in PRESETS:
        return settings.provider_model or ""
    preset = PRESETS[settings.provider]
    if preset.needs_key and not get_key(settings.provider):
        return settings.ollama_model
    return settings.provider_model or (preset.models[0] if preset.models else "")


def key_notice(settings: Settings, api_key: str | None) -> str | None:
    """'Add a <provider> key in Settings' when the chosen provider has no saved key and no login; None when it can answer."""
    if settings.provider == "claude":
        return None if (api_key or cli_ready()) else missing_key_text("claude")
    preset = PRESETS.get(settings.provider)
    if preset is None or not preset.needs_key or get_key(settings.provider):
        return None
    return missing_key_text(settings.provider)


def build_router(settings: Settings, api_key: str | None, agent: str = "hippoherman") -> Router:
    return Router(
        _primary(settings, api_key, agent),
        OllamaProvider(settings.ollama_model, settings.ollama_host),
        notice=key_notice(settings, api_key),
    )


def _primary(
    settings: Settings, api_key: str | None, agent: str = "hippoherman"
) -> Provider | None:
    if settings.provider == "claude":
        # A saved API key is called directly; the Claude Code login is used only when no key is saved.
        if api_key:
            return ClaudeProvider(api_key, settings.claude_model)
        if cli_ready():
            return ClaudeCliProvider(
                settings.claude_model, agent, vault=str(settings.vault) if settings.vault else None
            )
        return None
    preset = PRESETS[settings.provider]
    key = get_key(settings.provider)
    if preset.needs_key and not key:
        # Logged: a chosen provider that is not ready must not look like a silent switch.
        logger.warning("no key for %s; the assistant will use Ollama", settings.provider)
        return None
    model = settings.provider_model or (preset.models[0] if preset.models else "")
    base_url = settings.local_servers.get(settings.provider, preset.base_url)
    return OpenAICompatProvider(settings.provider, base_url, model, key)
