"""Git run by the app in folders an agent can write to.

A repository's own config and hooks can name programs that git runs. The app runs outside the agent
sandbox, so those must never start from here.
"""

import subprocess
from pathlib import Path

# Given on the command line, these win over anything the repository's config says.
OPTIONS = (
    "-c", "core.hooksPath=/dev/null",
    "-c", "core.fsmonitor=false",
    "-c", "commit.gpgsign=false",
    "-c", "log.showSignature=false",
)  # fmt: skip


def check(folder: object) -> None:
    """Refuse a repository whose own config sets a filter: its program names cannot be switched off.
    Filters from the user's own config (git-lfs, say) are left alone."""
    done = subprocess.run(
        ["git", "-C", str(Path(str(folder))), "config", "--show-scope", "--includes", "--list"],
        capture_output=True,
        text=True,
        errors="replace",
        timeout=10,
        check=False,
    )
    for line in done.stdout.splitlines():
        scope, _, entry = line.partition("\t")
        if scope in ("local", "worktree") and entry.startswith("filter."):
            raise ValueError(
                "This repository's own git config sets a filter program, so the app will not run git in it."
            )
