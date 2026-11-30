"""Documents in the vault that are not notes (7.12): plain text, CSV and PDF files, searched and read.

An index of their text is kept in memory. Each search checks every file's modification time and reads again only
the files that changed or were added, and drops the ones that are gone, so the index follows the folder without a
background job. When Ollama has an embedding model, each document also gets a vector, and a search finds documents
close in meaning as well as by words. A PDF's text comes from the `pdftotext` program (poppler) with a time limit.
"""

import logging
import os
import shutil
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from core import semantic

KINDS = (".txt", ".csv", ".pdf")
READ_MAX = 20_000
HITS_MAX = 20
FILES_MAX = 2000
PDF_PAGES = 50
PDF_TIMEOUT_S = 10
SNIPPET = 80
INDEX_TEXT_MAX = 20_000
EMBED_TEXT_MAX = 2_000
EMBED_BATCH = 16
SIMILAR_MIN = 0.5  # cosine similarity a document needs to be listed as close in meaning
_cache: dict[tuple[str, float], str] = {}
# Absolute path -> {"mtime", "text", "v"} (v: the embedding vector, or None). Shared by the app and the tools.
_index: dict[str, dict[str, Any]] = {}
_lock = threading.Lock()
logger = logging.getLogger("hippocampus.documents")
Embed = Callable[[list[str]], list[list[float]]]


def files(root: Path) -> list[Path]:
    """The documents under the vault, skipping hidden folders and files, in path order, at most FILES_MAX."""
    found: list[Path] = []
    for dirpath, dirnames, names in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        for name in sorted(names):
            if not name.startswith(".") and Path(name).suffix.lower() in KINDS:
                found.append(Path(dirpath) / name)
                if len(found) >= FILES_MAX:
                    return found
    return found


def text_of(path: Path) -> str:
    """The text of one document. A PDF needs `pdftotext`; without it, ValueError says so."""
    if path.suffix.lower() != ".pdf":
        return path.read_text(encoding="utf-8", errors="replace")
    key = (str(path), path.stat().st_mtime)
    with _lock:
        if key in _cache:
            return _cache[key]
    program = shutil.which("pdftotext")
    if program is None:
        raise ValueError("PDFs cannot be read: the pdftotext program (poppler) is not installed")
    try:
        done = subprocess.run(
            [program, "-l", str(PDF_PAGES), "-enc", "UTF-8", str(path), "-"],
            capture_output=True,
            timeout=PDF_TIMEOUT_S,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise ValueError(f"{path.name} took too long to read") from error
    if done.returncode != 0:
        raise ValueError(f"{path.name} could not be read as a PDF")
    text = done.stdout.decode("utf-8", errors="replace")
    with _lock:
        _cache[key] = text
    return text


def inside(root: Path, value: object) -> Path:
    """A document path inside the vault, or ValueError."""
    if not isinstance(value, str) or Path(value).suffix.lower() not in KINDS:
        raise ValueError(f'"path" must be a {", ".join(KINDS)} file inside the vault')
    target = (root / value).resolve()
    if not target.is_relative_to(root) or not target.is_file():
        raise ValueError("no document at that path")
    if any(part.startswith(".") for part in target.relative_to(root).parts):
        raise ValueError("hidden folders are never read")
    return target


def embedder() -> Embed | None:
    """Embeddings from the installed Ollama model, or None when Ollama is off or has no embedding model."""
    model = semantic.installed_embedding_model()
    if model is None:
        return None
    return lambda texts: semantic.ollama_embed(texts, model)


def refresh(root: Path, embed: Embed | None = None) -> dict[str, int]:
    """Bring the index up to date. Only new or changed documents are read again, and gone ones are dropped.

    With `embed`, each document that is read again also gets a vector. A failed embedding is logged and the
    documents are kept without vectors, so the text search still works.
    """
    prefix = str(root) + os.sep
    with _lock:
        old = {key: row for key, row in _index.items() if key.startswith(prefix)}
    fresh: dict[str, dict[str, Any]] = {}
    todo: list[tuple[str, float, str]] = []
    for path in files(root):
        key = str(path)
        try:
            mtime = path.stat().st_mtime
        except OSError:
            continue
        kept = old.get(key)
        if kept is not None and kept["mtime"] == mtime:
            fresh[key] = kept
            continue
        try:
            text = text_of(path)[:INDEX_TEXT_MAX]
        except (OSError, ValueError) as error:
            logger.warning("document %s is not indexed: %s", key, error)
            text = ""
        todo.append((key, mtime, text))
        fresh[key] = {"mtime": mtime, "text": text, "v": None}
    if embed is not None and todo:
        try:
            for start in range(0, len(todo), EMBED_BATCH):
                part = todo[start : start + EMBED_BATCH]
                vectors = embed([f"{Path(k).stem}\n{t[:EMBED_TEXT_MAX]}" for k, _, t in part])
                for (key, _, _), vector in zip(part, vectors, strict=False):
                    fresh[key]["v"] = vector
        except (ValueError, OSError) as error:
            logger.warning("documents are indexed by text only: %s", error)
    with _lock:
        for key in old:
            if key not in fresh:
                _index.pop(key, None)
        _index.update(fresh)
    return {"files": len(fresh), "read": len(todo)}


def search(root: Path, query: str, embed: Embed | None = None) -> list[str]:
    """One line per matching document: its path and the text around the first match. Names match too.

    Documents close in meaning to the question are listed after them, marked "(similar in meaning)", when an
    embedding model is installed.
    """
    needle = query.strip().casefold()
    if not needle:
        raise ValueError('"query" is empty')
    if embed is None:
        embed = embedder()
    refresh(root, embed)
    prefix = str(root) + os.sep
    with _lock:
        rows = sorted((key, row) for key, row in _index.items() if key.startswith(prefix))
    hits: list[str] = []
    matched: set[str] = set()
    for key, row in rows:
        rel = Path(key).relative_to(root).as_posix()
        text = row["text"]
        at = text.casefold().find(needle)
        if at < 0 and needle not in rel.casefold():
            continue
        matched.add(key)
        snippet = (
            " ".join(text[max(0, at - SNIPPET) : at + len(needle) + SNIPPET].split())
            if at >= 0
            else ""
        )
        hits.append(f"{rel}: {snippet}" if snippet else rel)
        if len(hits) >= HITS_MAX:
            return hits
    vectored = [(key, row["v"]) for key, row in rows if row["v"] and key not in matched]
    if embed is not None and vectored:
        try:
            [question] = embed([query.strip()])
        except (ValueError, OSError) as error:
            logger.warning("meaning search is off for this question: %s", error)
            return hits
        ranked = sorted(
            ((semantic._cosine(question, vector), key) for key, vector in vectored), reverse=True
        )
        for score, key in ranked:
            if score < SIMILAR_MIN or len(hits) >= HITS_MAX:
                break
            hits.append(f"{Path(key).relative_to(root).as_posix()}: (similar in meaning)")
    return hits


def state(root: Path) -> dict[str, Any]:
    """How many documents the index holds, and whether they have vectors."""
    prefix = str(root) + os.sep
    with _lock:
        rows = [row for key, row in _index.items() if key.startswith(prefix)]
    return {
        "documents": len(rows),
        "with_meaning": sum(1 for row in rows if row["v"]),
    }
