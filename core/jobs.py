"""Scheduled notes jobs. Each job repeats every N days. Its state lives in data/storage/jobs.json.

The sidecar checks the list about once a minute and runs each enabled job that is due.
"""

import json
import logging
import re
import threading
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path

from core import safe_write

logger = logging.getLogger("hippocampus.jobs")
KINDS = ("link_check", "daily_brief")
DEFAULTS = (
    {"id": "link-check", "name": "Weekly link check", "kind": "link_check", "every_days": 7},
    {"id": "daily-brief", "name": "Daily brief note", "kind": "daily_brief", "every_days": 1},
)
_lock = threading.Lock()


@dataclass(frozen=True)
class Job:
    id: str
    name: str
    kind: str
    every_days: int
    enabled: bool = False
    last_run: str | None = None


def load(path: Path) -> list[Job]:
    """The saved jobs, with any default job missing from the file added (switched off)."""
    saved: dict[str, dict[str, object]] = {}
    if path.is_file():
        try:
            for row in json.loads(path.read_text(encoding="utf-8")):
                saved[str(row["id"])] = row
        except (ValueError, KeyError, TypeError):
            logger.warning("jobs file is unreadable; using the defaults")
    jobs = []
    for default in DEFAULTS:
        row = {**default, "enabled": False, "last_run": None, **saved.get(default["id"], {})}
        jobs.append(Job(**{k: row[k] for k in Job.__dataclass_fields__}))
    # Jobs the owner added in the window: kept as saved, when they name a known kind.
    defaults = {str(d["id"]) for d in DEFAULTS}
    for job_id, row in saved.items():
        if job_id not in defaults and row.get("kind") in KINDS:
            full = {"enabled": False, "last_run": None, **row}
            jobs.append(Job(**{k: full[k] for k in Job.__dataclass_fields__}))
    return jobs


def save(path: Path, jobs: list[Job]) -> None:
    with _lock:
        safe_write.write_text(path, json.dumps([asdict(job) for job in jobs], indent=2))


def add_job(jobs: list[Job], name: object, kind: object, every_days: object) -> list[Job]:
    """A new job of a known kind, switched off until the owner turns it on. Its id comes from the name."""
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 60:
        raise ValueError("a job needs a name of 1 to 60 characters")
    if kind not in KINDS:
        raise ValueError(f"kind must be one of: {', '.join(KINDS)}")
    if (
        isinstance(every_days, bool)
        or not isinstance(every_days, int)
        or not 1 <= every_days <= 365
    ):
        raise ValueError('"every_days" must be a whole number from 1 to 365')
    stem = "-".join(re.findall(r"[a-z0-9]+", name.strip().lower())) or "job"
    taken = {job.id for job in jobs}
    job_id, n = stem, 2
    while job_id in taken:
        job_id, n = f"{stem}-{n}", n + 1
    return [*jobs, Job(id=job_id, name=name.strip(), kind=str(kind), every_days=every_days)]


def set_job(jobs: list[Job], job_id: str, enabled: bool, every_days: int | None) -> list[Job]:
    if not any(job.id == job_id for job in jobs):
        raise ValueError(f"no job named {job_id}")
    if every_days is not None and (not isinstance(every_days, int) or every_days < 1):
        raise ValueError('"every_days" must be a whole number of 1 or more')
    out = []
    for job in jobs:
        if job.id == job_id:
            job = replace(job, enabled=enabled, every_days=every_days or job.every_days)
        out.append(job)
    return out


def is_due(job: Job, now: datetime) -> bool:
    if not job.enabled:
        return False
    if job.last_run is None:
        return True
    return now - datetime.fromisoformat(job.last_run) >= timedelta(days=job.every_days)


def run_due(
    jobs: list[Job], now: datetime, runners: dict[str, Callable[[], str]]
) -> tuple[list[Job], list[str]]:
    """Run each due job once. Returns the updated jobs and one result line per job run."""
    out, results = [], []
    for job in jobs:
        if is_due(job, now):
            try:
                results.append(f"{job.name}: {runners[job.kind]()}")
            except Exception:
                logger.exception("Job %s failed", job.id)
                results.append(f"{job.name}: failed")
            job = replace(job, last_run=now.isoformat(timespec="seconds"))
        out.append(job)
    return out, results


def run_now(
    jobs: list[Job], job_id: str, now: datetime, runners: dict[str, Callable[[], str]]
) -> tuple[list[Job], str]:
    """Run one job at once, whether or not it is due or switched on. Returns the updated jobs and its result line."""
    if not any(job.id == job_id for job in jobs):
        raise ValueError(f"no job named {job_id}")
    out, result = [], ""
    for job in jobs:
        if job.id == job_id:
            try:
                result = f"{job.name}: {runners[job.kind]()}"
            except Exception:
                logger.exception("Job %s failed", job.id)
                result = f"{job.name}: failed"
            job = replace(job, last_run=now.isoformat(timespec="seconds"))
        out.append(job)
    return out, result
