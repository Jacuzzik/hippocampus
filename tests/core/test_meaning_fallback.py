"""Memory search by meaning: an installed Ollama embedding model is used; without one, text search runs."""

import json
from pathlib import Path
from typing import Any

import pytest

import core.__main__ as sidecar
from core import semantic
from core.settings import Settings

MEMORY = "---\ncreated_by: assistant\n---\n{a}\n"


class FakeReply:
    def __init__(self, data: Any) -> None:
        self._body = json.dumps(data).encode()

    def __enter__(self) -> "FakeReply":
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def read(self) -> bytes:
        return self._body


def _tags(names: list[str]) -> Any:
    return lambda *a, **k: FakeReply({"models": [{"name": n} for n in names]})


def test_nomic_embed_text_is_preferred_over_other_embedding_models(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        semantic.urllib.request,
        "urlopen",
        _tags(["llama3:8b", "bge-m3", "nomic-embed-text:latest"]),
    )
    assert semantic.installed_embedding_model() == "nomic-embed-text:latest"
    monkeypatch.setattr(semantic.urllib.request, "urlopen", _tags(["bge-m3", "llama3:8b"]))
    assert semantic.installed_embedding_model() == "bge-m3"
    monkeypatch.setattr(semantic.urllib.request, "urlopen", _tags(["llama3:8b"]))
    assert semantic.installed_embedding_model() is None


def test_no_ollama_means_no_embedding_model(monkeypatch: pytest.MonkeyPatch) -> None:
    def refused(*a: object, **k: object) -> None:
        raise OSError("connection refused")

    monkeypatch.setattr(semantic.urllib.request, "urlopen", refused)
    assert semantic.installed_embedding_model() is None


def test_meaning_search_uses_the_installed_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(semantic.urllib.request, "urlopen", _tags(["nomic-embed-text"]))
    used: list[str] = []

    def fake_embed(texts: list[str], model: str = "") -> list[list[float]]:
        used.append(model)
        return [[1.0, 0.0] if "tea" in t or "drink" in t else [0.0, 1.0] for t in texts]

    monkeypatch.setattr(semantic, "ollama_embed", fake_embed)
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "log.md").write_text(MEMORY.format(a="tea"), encoding="utf-8")
    (vault / "walk.md").write_text(MEMORY.format(a="a walk"), encoding="utf-8")
    session = sidecar.Session(tmp_path / "storage", Settings(), emit=lambda e: None)
    session.open(vault)
    found = session.dispatch({"method": "memory_search", "query": "drink", "mode": "meaning"})
    assert found["mode"] == "meaning" and "notice" not in found
    assert found["hits"][0]["path"] == "log.md"
    assert used and set(used) == {"nomic-embed-text"}
    assert session.dispatch({"method": "memory_status"})["ready"] is True


def test_a_failed_embedding_falls_back_to_text_with_the_notice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(semantic.urllib.request, "urlopen", _tags(["nomic-embed-text"]))

    def stopped(texts: list[str], model: str = "") -> list[list[float]]:
        raise semantic.NoModel("Ollama is not running here.")

    monkeypatch.setattr(semantic, "ollama_embed", stopped)
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "log.md").write_text(MEMORY.format(a="tea"), encoding="utf-8")
    session = sidecar.Session(tmp_path / "storage", Settings(), emit=lambda e: None)
    session.open(vault)
    found = session.dispatch({"method": "memory_search", "query": "tea", "mode": "meaning"})
    assert found["mode"] == "text" and found["hits"] == ["log.md"]
    assert found["notice"].startswith("Search by meaning needs Ollama with an embedding model")
