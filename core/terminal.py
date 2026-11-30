"""A real terminal per added agent: the agent's own CLI runs in a pseudo-terminal and its screen streams to the app.

Claude uses the agent's Claude Code session (ai/cli_sessions.py), so the terminal and the chat share one conversation.
"""

import codecs
import json
import logging
import os
import re
import shlex
import shutil
import signal
import struct
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ai import cli_sessions
from core import approvals, autonomy, commit_queue, sandbox
from core.mcp_config import default_servers
from core.settings import HIVE_DIR, ROOT, load_settings
from tools.vault_mcp import VAULT_TOOLS, mcp_config

logger = logging.getLogger("hippocampus.terminal")

try:  # Unix only. On Windows this module still loads, and starting a terminal says why it cannot.
    import fcntl
    import pty
    import termios
except ImportError:  # pragma: no cover - Windows
    fcntl = pty = termios = None  # type: ignore[assignment]

# How much recent output a terminal keeps for replay on reopen.
SCREEN_BYTES = 200_000

# Provider name (as the app stores it) to the CLI that runs for it in the terminal.
CLI_FOR = {
    "claude": "claude",
    "codex": "codex",
    "ollama": "ollama",
    "antigravity": "agy",
    "gemini-cli": "gemini",
}


class Terminals:
    def __init__(
        self,
        emit: Callable[[dict[str, Any]], None],
        screen_dir: Path | None = None,
        on_crash: Callable[[str, int], None] | None = None,
    ) -> None:
        self.emit = emit
        # Called with the agent and its exit code when a CLI ends with an error we did not ask for.
        self.on_crash = on_crash
        # Where each terminal's recent output is kept between app restarts.
        self.screen_dir = screen_dir
        # Where an agent that asks first leaves its approval requests (N.12).
        self.approvals_dir = screen_dir.parent / "approvals" if screen_dir else None
        self.saved_at: dict[str, float] = {}
        self.procs: dict[str, tuple[subprocess.Popen, int]] = {}
        # How each agent's briefing reached its CLI in this run, in plain words for the card.
        self.briefing_delivery: dict[str, str] = {}
        # The autonomy level each agent's CLI was started with, in plain words for its panel (7.20).
        self.autonomy_text: dict[str, str] = {}
        # The exit code of each agent's CLI that ended with an error we did not ask for; cleared when it starts again.
        self.crashed: dict[str, int] = {}
        # The command each agent's terminal was started with; it has no keys or secrets, only the CLI and its flags.
        self.argvs: dict[str, list[str]] = {}
        # The folder each agent works in, and a short cache of its last command (the card refreshes every 3 seconds).
        self.folders: dict[str, str] = {}
        # The provider and model each running terminal was started with, to notice a change.
        self.specs: dict[str, tuple[str, str]] = {}
        self.last_cmd_cache: dict[str, tuple[float, str | None]] = {}
        # When each terminal started and when it last printed, for its Working / Idle status.
        self.started_at: dict[str, float] = {}
        self.last_output: dict[str, float] = {}
        # The recent output of each terminal, so a reopened terminal shows what was on screen.
        self.screens: dict[str, bytearray] = {}
        self.lock = threading.Lock()
        # One typed line at a time per agent. Two lines typed at once (the start-up inbox and the remote
        # control command) landed in the same input bar and were sent to the model as one message.
        self._type_locks: dict[str, threading.Lock] = {}
        self._type_guard = threading.Lock()
        self.last_typed: dict[str, float] = {}
        # Agents whose terminal the app stopped on purpose (no error line for those).
        self.stopping: set[str] = set()
        # Agents whose old CLI was replaced by a new start, so its late exit is not shown.
        self.replaced: set[str] = set()
        # The last start or stop of each agent's terminal: (time, "started" or "stopped"), shown on the Monitor tab.
        self.events: dict[str, tuple[float, str]] = {}
        # When /remote-control was typed into each agent's terminal in this run (7.32).
        self.remote_sent: dict[str, float] = {}

    def _log_event(self, agent: str, what: str) -> None:
        """Remember and append one start or stop of an agent's terminal, to agent-events.jsonl beside the screens."""
        now = time.time()
        self.events[agent] = (now, what)
        if self.screen_dir is None:
            return
        try:
            with (self.screen_dir.parent / "agent-events.jsonl").open("a", encoding="utf-8") as log:
                log.write(json.dumps({"ts": now, "agent": agent, "event": what}) + "\n")
        except OSError:
            pass

    def start(
        self,
        agent: str,
        provider: str,
        rows: int,
        cols: int,
        model: str = "",
        folder: str | None = None,
        briefing: str = "",
        vault: str | None = None,
        block_tools: bool = False,
        shell: bool = False,
        command: str = "",
        autonomy_level: object = None,
        plugin_dirs: list[str] | None = None,
    ) -> dict[str, Any]:
        custom = provider == "custom"
        folder = ensure_folder(folder, vault)
        if custom and not sandbox.available():
            # A custom command can be any program, so it runs only where the app folder stays read-only.
            raise RuntimeError(
                "A custom command runs only inside the sandbox, and bubblewrap cannot start on this computer."
            )
        with self.lock:
            running = self.procs.get(agent)
            if running is not None and running[0].poll() is None:
                old_provider, old_model = self.specs.get(agent, ("", ""))
                changed = old_provider != provider or (bool(model) and old_model != model)
                if changed:
                    # The provider or model was changed: stop the old CLI so the new one starts in its place.
                    self.stopping.add(agent)
                    # The old CLI's exit is not the new session's: its pump must not report it.
                    self.replaced.add(agent)
                    running[0].terminate()
                    try:
                        running[0].wait(timeout=1)
                    except subprocess.TimeoutExpired:
                        running[0].kill()
                    # Its pump closes the pty when the old CLI exits; closing it here too reused a number for the new one.
                    self.procs.pop(agent, None)
                    running = None
            if running is not None and running[0].poll() is None:
                # Reattaching: the new screen is blank, so resize one row off and back to make the CLI redraw.
                self._resize_running(running[0], running[1], rows + 1, cols)
                self._resize_running(running[0], running[1], rows, cols)
                # "reattached" tells the caller that no CLI was started, so start-up messages are not sent again.
                return {"running": True, "reattached": True, "replay": self._replay(agent)}
            previous = self.specs.get(agent)
            if previous and (previous[0] != provider or (model and previous[1] != model)):
                # A new engine starts a new session: its screen starts blank, not with the old session's output.
                self.screens.pop(agent, None)
                if self.screen_dir is not None:
                    (self.screen_dir / f"{agent}.bin").unlink(missing_ok=True)
            # A changed provider or model starts a new session; the same one keeps its history.
            # A start with no model (the main terminal) does not count as a change.
            if model:
                cli_sessions.set_engine_for(agent, f"{provider} {model}")
            # An agent that has started on this engine before resumes its session in every CLI, not only Claude Code.
            resume = bool(cli_sessions.get(agent).get("started"))
            brief_path = self._write_briefing(agent, briefing)
            # The shell for every agent comes only with the sandbox: without it a normal agent gets no shell.
            sandboxed = custom or (shell and sandbox_for(provider))
            # The main agent keeps its CLI's own default; a blocked agent has its tools taken away instead.
            level = None
            if agent != "hippoherman" and not block_tools and autonomy_level is not None:
                level = autonomy.effective(
                    provider,
                    autonomy_level,
                    sandboxed=sandboxed,
                    folder_in_app=_folder_in_app(folder, vault),
                )
            argv = _command(
                agent,
                provider,
                model,
                brief_path,
                vault,
                block_tools,
                resume,
                shell=sandboxed and not custom,
                command=command,
                level=level,
                folder=folder,
                plugin_dirs=plugin_dirs,
                approvals_dir=self.approvals_dir,
            )
            if level is None:
                self.autonomy_text.pop(agent, None)
            else:
                self.autonomy_text[agent] = autonomy.describe(provider, autonomy_level, level)
            run_argv = _sandboxed(argv, agent, folder, vault) if sandboxed else argv
            if pty is None:
                raise RuntimeError(
                    "Agent terminals need Linux or macOS; Windows is not supported yet."
                )
            master, slave = pty.openpty()
            self._resize(slave, rows, cols)
            try:
                proc = subprocess.Popen(
                    run_argv,
                    stdin=slave,
                    stdout=slave,
                    stderr=slave,
                    # CLAUDE_CODE_CHILD_SESSION turns off transcript saving, so the agent's session could not be resumed.
                    env={
                        **{k: v for k, v in os.environ.items() if k != "CLAUDE_CODE_CHILD_SESSION"},
                        "TERM": "xterm-256color",
                        **provider_env(provider),
                    },
                    # The agent's own folder is its working directory (made by ensure_folder before the start).
                    cwd=folder or None,
                    start_new_session=True,
                    close_fds=True,
                )
            except OSError as cause:
                os.close(master)
                raise RuntimeError(f"Could not start {run_argv[0]}: {cause}") from cause
            finally:
                os.close(slave)
            if provider != "claude" or argv[1:2] == ["--session-id"] or argv[1:2] == ["--resume"]:
                cli_sessions.mark_started(agent)
            self.procs[agent] = (proc, master)
            self.crashed.pop(agent, None)
            if not brief_path:
                self.briefing_delivery.pop(agent, None)
            elif provider == "claude":
                self.briefing_delivery[agent] = "Delivered at start, as a system prompt file"
            elif provider in OPENCODE_FOR:
                self.briefing_delivery[agent] = "Delivered at start, as the first prompt"
            else:
                self.briefing_delivery[agent] = "Waiting for the CLI to be ready"
            # Only Claude Code takes the briefing as a flag. Every other CLI gets a short first message pointing at the briefing file.
            if brief_path and provider != "claude" and provider not in OPENCODE_FOR:
                threading.Thread(
                    target=self._send_briefing, args=(agent, proc, master, brief_path), daemon=True
                ).start()
            # Claude terminals start Remote Control, so the agent can be reached from the Claude apps.
            if provider == "claude":
                threading.Thread(
                    target=self._send_remote_control, args=(agent, proc, master), daemon=True
                ).start()
            self.specs[agent] = (
                provider,
                model
                or (
                    self.specs.get(agent, ("", ""))[1]
                    if self.specs.get(agent, ("", ""))[0] == provider
                    else ""
                ),
            )
            # The briefing is kept out of the shown command: it is long, and it is text, not a flag to read.
            self.argvs[agent] = (
                argv[: argv.index("--append-system-prompt-file")]
                if "--append-system-prompt-file" in argv
                else argv
            )
            self.folders[agent] = folder or ""
            self.started_at[agent] = time.time()
            self.last_output.pop(agent, None)
            self._log_event(agent, "started")
            # The earlier screen (kept across restarts) is shown first; the new output follows it.
            replay = self._replay(agent)
        threading.Thread(target=self._pump, args=(agent, proc, master), daemon=True).start()
        return {"running": True, "replay": replay}

    def _send_briefing(
        self, agent: str, proc: subprocess.Popen, master: int, brief_path: str
    ) -> None:
        """Types the briefing pointer into the CLI once its screen has drawn and gone quiet, so the input is not lost in a half-started screen. Skipped if that terminal has stopped or been replaced."""
        started = time.time()
        deadline = started + BRIEFING_WAIT_MAX_S
        while time.time() < deadline:
            if proc.poll() is not None or self.procs.get(agent, (None, None))[1] != master:
                self._log_event(agent, "briefing pointer skipped: CLI stopped before it was sent")
                self.briefing_delivery[agent] = "Not delivered: the CLI stopped first"
                return
            first = self.last_output.get(agent)
            if first is not None and time.time() - started >= BRIEFING_DELAY_S:
                break
            time.sleep(0.5)
        # Past the deadline the pointer is still sent if the CLI is running, rather than dropped without a trace.
        if proc.poll() is not None or self.procs.get(agent, (None, None))[1] != master:
            self._log_event(agent, "briefing pointer skipped: CLI stopped before it was sent")
            self.briefing_delivery[agent] = "Not delivered: the CLI stopped first"
            return
        message = f"Your briefing is in {brief_path}. Read it now and follow it for this session."
        for attempt in range(1, BRIEFING_TRIES + 1):
            sent_at = time.time()
            try:
                os.write(master, message.encode("utf-8"))
                time.sleep(SUBMIT_DELAY_S)
                os.write(master, b"\r")
            except OSError as cause:
                self._log_event(agent, f"briefing pointer failed (try {attempt}): {cause}")
                if attempt == BRIEFING_TRIES or proc.poll() is not None:
                    self.briefing_delivery[agent] = "Not delivered: typing it in failed"
                    return
                time.sleep(BRIEFING_RETRY_S)
                continue
            self._log_event(agent, "briefing pointer sent")
            # A CLI that took the line draws something in answer; one that is still starting up does not.
            if self._reacted(agent, sent_at):
                note = "" if attempt == 1 else f" (took {attempt} tries)"
                self.briefing_delivery[agent] = f"Delivered: typed into the terminal{note}"
                return
            self._log_event(agent, f"briefing pointer: no reaction from the CLI (try {attempt})")
        self.briefing_delivery[agent] = "Typed, but the CLI did not react: use Resend briefing"

    def _reacted(self, agent: str, since: float) -> bool:
        """True when the CLI printed something after `since`, within BRIEFING_REACT_S."""
        deadline = time.time() + BRIEFING_REACT_S
        while True:
            if self.last_output.get(agent, 0.0) > since:
                return True
            if time.time() >= deadline:
                return False
            time.sleep(0.05)

    def _send_remote_control(self, agent: str, proc: subprocess.Popen, master: int) -> None:
        """Types /remote-control hipcmps-<agent> into a Claude terminal once it has drawn. Skipped if that terminal has stopped or been replaced."""
        started = time.time()
        deadline = started + BRIEFING_WAIT_MAX_S
        while time.time() < deadline:
            if proc.poll() is not None or self.procs.get(agent, (None, None))[1] != master:
                self._log_event(agent, "remote control skipped: CLI stopped before it was sent")
                return
            if (
                self.last_output.get(agent) is not None
                and time.time() - started >= REMOTE_CONTROL_DELAY_S
            ):
                break
            time.sleep(0.5)
        if proc.poll() is not None or self.procs.get(agent, (None, None))[1] != master:
            self._log_event(agent, "remote control skipped: CLI stopped before it was sent")
            return
        # A busy Claude queues typed text without submitting it, so wait until the terminal is Idle (no output for 10 seconds).
        # The check and the typing happen under one lock, so another typed line (the start-up inbox) cannot slip in between.
        idle_deadline = time.time() + REMOTE_CONTROL_IDLE_MAX_S
        while time.time() < idle_deadline:
            if proc.poll() is not None or self.procs.get(agent, (None, None))[1] != master:
                self._log_event(agent, "remote control skipped: CLI stopped before it was sent")
                return
            try:
                if self.send_line_when_quiet(agent, f"/remote-control hipcmps-{agent}"):
                    self._log_event(agent, "remote control sent")
                    self.remote_sent[agent] = time.time()
                    return
            except (OSError, RuntimeError) as cause:
                self._log_event(agent, f"remote control failed: {cause}")
                return
            time.sleep(REMOTE_CONTROL_RETRY_S)
        self._log_event(agent, "remote control skipped: the CLI stayed busy")

    def _write_briefing(self, agent: str, text: str) -> str:
        """The briefing is written to a file and passed by path, so its text is not on the command line or in the shown command."""
        if not text or self.screen_dir is None:
            return ""
        path = self.screen_dir.parent / "briefings" / f"{agent}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return str(path)

    def resend_briefing(self, agent: str) -> str:
        """Types the briefing pointer into a running CLI again, for a session that has drifted from its rules or was cleared. Returns the briefing's path."""
        if self.screen_dir is None:
            raise RuntimeError("This agent has no briefing file to point at.")
        path = self.screen_dir.parent / "briefings" / f"{agent}.md"
        if not path.is_file():
            raise RuntimeError("This agent has no briefing yet. Start its terminal first.")
        self.send_line(
            agent, f"Your briefing is in {path}. Read it again now and follow it for this session."
        )
        self._log_event(agent, "briefing pointer sent again")
        return str(path)

    def write(self, agent: str, data: str) -> None:
        running = self.procs.get(agent)
        if running is None or running[0].poll() is not None:
            raise RuntimeError("The terminal is not running. Open it again.")
        # os.write can accept only part of a large paste, so keep writing until every byte is in.
        view = memoryview(data.encode("utf-8"))
        while view:
            view = view[os.write(running[1], view) :]

    def send_line(self, agent: str, text: str) -> None:
        """Types the text, then presses Enter as its own write. A TUI such as Claude Code reads text and a trailing Enter in one write as a paste, so the Enter is ignored and the text sits in the input bar unsent."""
        with self._type_lock(agent):
            self._type(agent, text)

    def send_line_when_quiet(self, agent: str, text: str) -> bool:
        """Types the line only if the CLI is idle and nothing was typed in the last few seconds.

        Returns False without typing when it is busy, so the caller can try again later. A command
        such as /remote-control typed while the CLI is busy is queued as a chat message instead.
        """
        with self._type_lock(agent):
            if self.info(agent)["status"] == "Working":
                return False
            if time.time() - self.last_typed.get(agent, 0.0) < TYPE_GAP_S:
                return False
            self._type(agent, text)
            return True

    def _type_lock(self, agent: str) -> threading.Lock:
        with self._type_guard:
            return self._type_locks.setdefault(agent, threading.Lock())

    def _type(self, agent: str, text: str) -> None:
        self.write(agent, text)
        time.sleep(SUBMIT_DELAY_S)
        self.write(agent, "\r")
        self.last_typed[agent] = time.time()

    def resize(self, agent: str, rows: int, cols: int) -> None:
        running = self.procs.get(agent)
        if running is not None and running[0].poll() is None:
            self._resize_running(running[0], running[1], rows, cols)

    def stop(self, agent: str) -> None:
        running = self.procs.get(agent)
        if running is not None and running[0].poll() is None:
            # A stop we asked for is not a failure: _pump shows no error line for it.
            self.stopping.add(agent)
            running[0].terminate()

    def detach(self, agent: str) -> dict[str, Any]:
        """Leaves the agent's CLI running with no window on it. Only stop ends a CLI; a later start reattaches to it."""
        running = self.procs.get(agent)
        alive = running is not None and running[0].poll() is None
        if alive:
            self._save(agent)
        return {"running": alive}

    def remote_status(self, agent: str) -> dict[str, Any]:
        """Remote control (7.32), read back from the agent's own terminal: "connected" with the link
        the CLI printed, "waiting" when the command was typed but no link is on screen yet, "off"
        when it was never typed in this run, or "stopped" when the terminal is not running."""
        running = self.procs.get(agent)
        if running is None or running[0].poll() is not None:
            return {"state": "stopped", "url": None}
        if agent not in self.remote_sent:
            return {"state": "off", "url": None}
        with self.lock:
            screen = bytes(self.screens.get(agent, b"")[-REMOTE_SCAN_BYTES:])
        text = ANSI_ESCAPE.sub("", screen.decode("utf-8", errors="replace"))
        links = REMOTE_LINK.findall(text)
        if links:
            return {"state": "connected", "url": links[-1].rstrip(".,)")}
        return {"state": "waiting", "url": None}

    def info(self, agent: str) -> dict[str, Any]:
        """The command the agent's terminal runs and its status: Working or Idle, or None when stopped."""
        running = self.procs.get(agent)
        if running is None or running[0].poll() is not None:
            return {
                "command": None,
                "status": None,
                "last": self._last_command(agent),
                "model": cli_sessions.last_model(agent),
                "delivery": self.briefing_delivery.get(agent),
                "crashed": self.crashed.get(agent),
            }
        last = self.last_output.get(agent)
        running = cli_sessions.open_tool_calls(agent)
        status = "Working" if running or (last is not None and time.time() - last < 10) else "Idle"
        # The newest command, shown on the card when nothing is running.
        last_cmd = self._last_command(agent)
        # Show the CLI and its flags, not the folder and vault paths that follow --add-dir.
        shown = self.argvs.get(agent, [])
        if "--add-dir" in shown:
            shown = shown[: shown.index("--add-dir")]
        command = " ".join([os.path.basename(shown[0]), *shown[1:]]) if shown else ""
        return {
            "command": command,
            "status": status,
            "running": running,
            "last": last_cmd,
            "model": cli_sessions.last_model(agent),
            "delivery": self.briefing_delivery.get(agent),
            "autonomy": self.autonomy_text.get(agent),
        }

    def _last_command(self, agent: str) -> str | None:
        """The agent's newest command: Claude's transcript first, then the Codex sessions run in its folder. Cached for 10 seconds."""
        cached = self.last_cmd_cache.get(agent)
        if cached is not None and time.time() - cached[0] < 10:
            return cached[1]
        found = cli_sessions.last_tool_call(agent)
        folder = self.folders.get(agent)
        if found is None and folder:
            found = cli_sessions.codex_last_tool(folder)
        if found is None and folder:
            found = cli_sessions.opencode_last_tool(folder)
        self.last_cmd_cache[agent] = (time.time(), found)
        return found

    def screen_size(self, agent: str) -> int:
        """Bytes of output kept for the agent's terminal: the size of its transcript, for the context estimate."""
        return len(self.screens.get(agent, b""))

    def _replay(self, agent: str) -> str:
        """The output to show when a terminal opens: kept in memory, or the saved copy after a restart."""
        if agent not in self.screens and self.screen_dir is not None:
            try:
                self.screens[agent] = bytearray((self.screen_dir / f"{agent}.bin").read_bytes())
            except OSError:
                pass
        return bytes(self.screens.get(agent, b"")).decode("utf-8", errors="replace")

    def _save(self, agent: str) -> None:
        self.saved_at[agent] = time.time()
        if self.screen_dir is None or agent not in self.screens:
            return
        try:
            self.screen_dir.mkdir(parents=True, exist_ok=True)
            (self.screen_dir / f"{agent}.bin").write_bytes(bytes(self.screens[agent]))
        except OSError:
            pass

    @staticmethod
    def _resize(fd: int, rows: int, cols: int) -> None:
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", max(rows, 1), max(cols, 1), 0, 0))

    @classmethod
    def _resize_running(cls, proc: subprocess.Popen, fd: int, rows: int, cols: int) -> None:
        """Set a running CLI's terminal size and tell it the size changed.

        The CLI runs in its own session with no controlling terminal, so the kernel does not send it
        the window-change signal by itself. Without the signal the CLI keeps drawing for its old width,
        which shows as overlapping and missing letters once the panel is a different width.
        """
        cls._resize(fd, rows, cols)
        try:
            # start_new_session makes the CLI its own group leader, so this reaches it and its children.
            os.killpg(proc.pid, signal.SIGWINCH)
        except (ProcessLookupError, PermissionError):
            pass

    def _pump(self, agent: str, proc: subprocess.Popen, master: int) -> None:
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        try:
            while True:
                try:
                    chunk = os.read(master, 4096)
                except OSError:
                    break
                if not chunk:
                    break
                with self.lock:
                    stale = self.procs.get(agent, (None, None))[0] is not proc
                if stale:
                    # The CLI this output came from was replaced by a model switch: its output must not reach the new screen.
                    continue
                self.last_output[agent] = time.time()
                screen = self.screens.setdefault(agent, bytearray())
                screen += chunk
                if len(screen) > SCREEN_BYTES:
                    # Cut the oldest output at a line break, so the replay never starts mid-sequence (a half escape code or half UTF-8 character shows as garbage).
                    cut = len(screen) - SCREEN_BYTES
                    newline = screen.find(b"\n", cut, cut + 4096)
                    del screen[: (newline + 1 if newline != -1 else cut)]
                if time.time() - self.saved_at.get(agent, 0) >= 5:
                    self._save(agent)
                self.emit({"event": "terminal", "agent": agent, "data": decoder.decode(chunk)})
        finally:
            code = proc.wait()
            self._save(agent)
            os.close(master)
            with self.lock:
                if self.procs.get(agent, (None, None))[0] is proc:
                    del self.procs[agent]
                    self._log_event(agent, "stopped")
            stopped_by_us = agent in self.stopping
            self.stopping.discard(agent)
            with self.lock:
                superseded = (
                    agent in self.replaced and self.procs.get(agent, (None, None))[0] is not proc
                )
                if superseded:
                    self.replaced.discard(agent)
            if superseded:
                # The old CLI of a replaced terminal: nothing to report. Leaving from here is on purpose.
                return  # noqa: B012
            if code != 0 and not stopped_by_us:
                self.crashed[agent] = code
                if self.on_crash is not None:
                    try:
                        self.on_crash(agent, code)
                    except Exception:
                        logger.exception("Could not record the exit of %s", agent)
                # Says what a failed exit usually means, so the terminal shows an error message, not just a code.
                self.emit(
                    {
                        "event": "terminal",
                        "agent": agent,
                        "data": f"\r\nError: the CLI stopped with code {code}. Check that it is installed and signed in, then open it again.\r\n",
                    }
                )
            # A stop we asked for is reported as stopped, not as a failed exit code.
            self.emit({"event": "terminal", "agent": agent, "exit": code, "stopped": stopped_by_us})


# API providers run in OpenCode's terminal UI: its provider id, and the environment variable it reads the key from.
# shortcut: the OpenCode provider ids and key names are not checked against a live key, so each one is unverified until tested.
OPENCODE_FOR = {
    "openai": ("openai", "OPENAI_API_KEY"),
    "xai": ("xai", "XAI_API_KEY"),
    "moonshot": ("moonshot", "MOONSHOT_API_KEY"),
    "gemini": ("google", "GOOGLE_GENERATIVE_AI_API_KEY"),
    "qwen": ("alibaba", "DASHSCOPE_API_KEY"),
    "deepseek": ("deepseek", "DEEPSEEK_API_KEY"),
    "mistral": ("mistral", "MISTRAL_API_KEY"),
    "groq": ("groq", "GROQ_API_KEY"),
    "openrouter": ("openrouter", "OPENROUTER_API_KEY"),
    "lmstudio": ("lmstudio", ""),
    "vllm": ("vllm", ""),
}


def _ollama_running() -> bool:
    """True when the Ollama server answers on this computer. Waits at most one second."""
    import urllib.request

    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=1):
            return True
    except OSError:
        return False


def engine_problem(provider: str) -> str | None:
    """Why the provider cannot run on this computer, or None when it can. Checked before the Monitor switches engine."""
    from ai.keys import get_key, missing_key_text

    if provider in OPENCODE_FOR:
        if shutil.which("opencode") is None:
            return "OpenCode is not installed. Install OpenCode, then apply again."
        env_name = OPENCODE_FOR[provider][1]
        if env_name and not get_key(provider):
            return f"{missing_key_text(provider)}, then apply again."
        return None
    name = CLI_FOR.get(provider)
    if name is None:
        return f'The terminal does not run "{provider}" yet.'
    if shutil.which(name) is None:
        return f"{name} is not installed. Install it, then apply again."
    if name == "ollama" and not _ollama_running():
        return "Ollama is not running. Start it, then apply again."
    return None


def provider_env(provider: str) -> dict[str, str]:
    """The API key an OpenCode provider needs, read from the app's key store; empty when none is saved."""
    if provider not in OPENCODE_FOR:
        return {}
    from ai.keys import get_key

    env_name = OPENCODE_FOR[provider][1]
    key = get_key(provider) if env_name else None
    return {env_name: key} if key else {}


# Tools a blocked agent may not use in Claude Code: no shell, no file writes, no web.
BLOCKED_CLAUDE_TOOLS = (
    "Bash",
    "Write",
    "Edit",
    "NotebookEdit",
    "WebFetch",
    "WebSearch",
    "mcp__vault",
)


# The briefing pointer is typed in once a CLI has printed and had BRIEFING_DELAY_S to draw its screen. It does not wait for quiet: TUIs such as OpenCode keep redrawing, so quiet never came and the pointer was dropped.
BRIEFING_DELAY_S = 6.0
BRIEFING_WAIT_MAX_S = 60.0
# The pointer is typed again when the CLI shows no reaction within BRIEFING_REACT_S, up to BRIEFING_TRIES times in all.
BRIEFING_TRIES = 3
BRIEFING_REACT_S = 8.0
BRIEFING_RETRY_S = 2.0
# Gap between typing a message and pressing Enter, so the CLI reads them as typing and not as one paste.
SUBMIT_DELAY_S = 0.5
# A line typed this recently means the CLI is about to be busy, even before it prints.
TYPE_GAP_S = 10.0
REMOTE_CONTROL_RETRY_S = 2.0
# Remote control status: the end of the screen that is read, and the shapes of a link and an escape.
REMOTE_SCAN_BYTES = 200_000
REMOTE_LINK = re.compile(r"https://claude\.ai/[A-Za-z0-9/_\-?=.&%]+")
ANSI_ESCAPE = re.compile(
    r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\\\)|\x1b[@-Z\\-_]"
)
# A Claude terminal gets /remote-control this long after it first draws.
REMOTE_CONTROL_DELAY_S = 15.0
# How long to wait for an idle Claude terminal before typing /remote-control anyway.
REMOTE_CONTROL_IDLE_MAX_S = 900.0


# The commands no agent's shell may run, and the rule that none may name the app folder.
SHELL_DENIED = (
    "rm",
    "rmdir",
    "mv",
    "cp",
    "git",
    "sudo",
    "chmod",
    "chown",
    "curl",
    "wget",
    "dd",
    "kill",
    "pkill",
    "ps",
    "pgrep",
    "top",
    "htop",
    "lsof",
    "ss",
    "netstat",
    "pidof",
    "claude",
)
# Inside the sandbox the operating system keeps the app read-only and other processes out of reach, so the
# shell is open (D.09: "not strict"). Only these stay denied, with any command that names the app folder.
SANDBOX_SHELL_DENIED = ("sudo", "claude")


def sandbox_for(provider: str) -> bool:
    """True when this provider's CLI can run in the sandbox here. Only Claude Code has been tested inside it;
    the other CLIs keep their own rules until each is tested."""
    return provider == "claude" and sandbox.available()


def _inside(path: Path, parent: Path) -> bool:
    return path == parent or parent in path.parents


def _sandboxed(argv: list[str], agent: str, folder: str | None, vault: str | None) -> list[str]:
    """The agent's command inside the sandbox: the app and the hive read-only; its own outbox, the hive's
    commits folder (so it can ask the app for a commit) and the note index writable."""
    outbox = HIVE_DIR / agent / "outbox"
    outbox.mkdir(parents=True, exist_ok=True)
    commits = HIVE_DIR / commit_queue.FOLDER
    commits.mkdir(parents=True, exist_ok=True)
    index = ROOT / "data" / "storage" / "index"
    vault_dir = Path(vault).resolve() if vault else None
    writable = [outbox, commits, index, *([vault_dir] if vault_dir else [])]
    work = Path(folder).resolve() if folder else None
    # The agent's own folder is writable, unless that would open the app or the hive: a folder inside the
    # app (other than the vault) or inside the hive stays read-only.
    if work is not None:
        in_vault = vault_dir is not None and _inside(work, vault_dir)
        if in_vault or not (_inside(work, ROOT) or _inside(work, HIVE_DIR.resolve())):
            writable.append(work)
    return sandbox.wrap(
        argv,
        app_root=ROOT,
        home=Path.home(),
        readonly=[HIVE_DIR, HIVE_DIR.parent / "briefings"],
        writable=writable,
        cwd=work,
    )


def ensure_folder(folder: str | None, vault: str | None) -> str | None:
    """The agent's working folder, made if it is missing. A relative name is made inside the vault.

    Raises when it cannot be made: a CLI must never silently run in the app's own folder instead.
    """
    if not folder or not folder.strip():
        return None
    path = Path(folder.strip()).expanduser()
    if not path.is_absolute():
        path = (Path(vault) if vault else Path.home()) / path
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError as cause:
        raise RuntimeError(f"Could not create the agent's folder {path}: {cause}") from cause
    return str(path.resolve())


def _folder_in_app(folder: str | None, vault: str | None) -> bool:
    """True when the agent works inside the app's own folder (the vault inside it does not count)."""
    if not folder:
        return False
    work = Path(folder).resolve()
    if vault and _inside(work, Path(vault).resolve()):
        return False
    return _inside(work, ROOT.resolve())


def _custom_argv(command: str) -> list[str]:
    """A custom command (7.02) split like a shell would, with its program found on PATH. No shell runs it."""
    try:
        argv = shlex.split(command)
    except ValueError as cause:
        raise RuntimeError(f"The custom command cannot be read: {cause}.") from cause
    if not argv:
        raise RuntimeError("This agent has no custom command. Edit the agent and type one.")
    binary = shutil.which(argv[0])
    if binary is None:
        raise RuntimeError(f"{argv[0]} is not installed or not on PATH.")
    return [binary, *argv[1:]]


def _command(
    agent: str,
    provider: str,
    model: str = "",
    briefing: str = "",
    vault: str | None = None,
    block_tools: bool = False,
    resume: bool = False,
    shell: bool = False,
    command: str = "",
    level: str | None = None,
    folder: str | None = None,
    plugin_dirs: list[str] | None = None,
    approvals_dir: Path | None = None,
) -> list[str]:
    if provider == "custom":
        return _custom_argv(command)
    perms = autonomy.flags(provider, level) if level else []
    # resume: the agent already ran on this engine, so its CLI continues the last session in its folder (each CLI scopes "last" to the working folder).
    if provider in OPENCODE_FOR:
        binary = shutil.which("opencode")
        if binary is None:
            raise RuntimeError(
                "opencode is not installed. Install OpenCode, then open this terminal again."
            )
        if not model:
            raise RuntimeError(f"Pick a model for {provider} first.")
        # OpenCode takes the briefing pointer as its first prompt: typed input sent to its screen was not taken.
        pointer = (
            [
                "--prompt",
                f"Your briefing is in {briefing}. Read it now and follow it for this session.",
            ]
            if briefing
            else []
        )
        return [
            binary,
            *(["--continue"] if resume else []),
            "-m",
            f"{OPENCODE_FOR[provider][0]}/{model}",
            *pointer,
        ]
    name = CLI_FOR.get(provider)
    if name is None:
        raise RuntimeError(f'The terminal does not run "{provider}" yet.')
    binary = shutil.which(name)
    if binary is None:
        raise RuntimeError(
            f"{name} is not installed. Install it, then sign in with `{name}` in a terminal."
        )
    if name == "ollama":
        # Ollama's run command keeps no session between starts, so there is nothing to resume.
        return [binary, "run", model]
    if name == "agy":
        # Antigravity takes the model as a flag (`agy --model <name>`).
        args = [binary, "--continue"] if resume else [binary]
        return args + (["--model", model] if model else []) + perms
    if name == "codex":
        # Codex takes the model as `--model <name>`; a blocked agent runs in Codex's read-only sandbox.
        args = [binary, "resume", "--last"] if resume else [binary]
        args += ["--model", model] if model else []
        return args + (["--sandbox", "read-only"] if block_tools else perms)
    if name == "gemini":
        # Gemini CLI takes the model as `--model <name>`, so a model change reaches it.
        args = [binary, "--resume", "latest"] if resume else [binary]
        return args + (["--model", model] if model else []) + perms
    if name != "claude":
        return [binary]
    entry = cli_sessions.get(agent)
    # Resume whenever Claude Code has saved this session, so its history is kept; otherwise start it under the same id.
    flag = "--resume" if cli_sessions.has_transcript(entry["id"]) else "--session-id"
    # Added agents get no access to the app's own code: Read, Edit and Write under the app folder are denied.
    # Claude Code reads a single leading slash as project-relative, so an absolute path needs a double slash to match.
    # Claude Code rejects a Write rule here ("never matches"); an Edit rule covers writes too.
    rules = [f"{tool}(/{ROOT}/**)" for tool in ("Read", "Edit")]
    if block_tools:
        # "Block tools": the agent may not run a shell, write files or use the web.
        rules += list(BLOCKED_CLAUDE_TOOLS)
    # The briefing applies to every start, resumed or new: it sets the rules (e.g. answer from the vault) for this run.
    brief = ["--append-system-prompt-file", briefing] if briefing else []
    # The vault is open to read and search; agents cannot run rm. Hub notes are protected from deletion in the app's tools.
    vault_dir = ["--add-dir", vault] if vault else []
    # The terminal gets the same vault tools as the chat, so its deletes go through the app's checks, not a shell.
    # A blocked agent gets no vault tools either: "block tools" means no shell and no MCP tools.
    use_vault = bool(vault) and not block_tools
    allowed = [f"mcp__vault__{name}" for name in VAULT_TOOLS] if use_vault else []
    # "Act without asking": the shell and the web run without a prompt; the deny rules below still win.
    if level == "full" and shell:
        allowed += list(autonomy.CLAUDE_FULL_TOOLS)
    # The tool servers: the vault's, and the default set every agent gets (as in Munder Difflin).
    servers = json.loads(mcp_config(vault))["mcpServers"] if use_vault and vault else {}
    if not block_tools:
        servers.update(default_servers(folder))
    # "Ask first": each shell command and file change waits for an answer in the app, which shows the exact
    # command or diff (N.12). No answer means Claude Code's own prompt, never an approval.
    # Human gates (7.19): a Claude agent under "Ask first" gets the hook for every change; any other Claude agent gets
    # it for changes outside its folder. A run with a spend gate (Settings: gates.spend_run_tokens) is checked on each call.
    gated = approvals_dir is not None and agent != "hippoherman" and not block_tools
    spend = load_settings().gates_spend_run_tokens if provider == "claude" and gated else 0
    hook: list[str] = []
    if gated and level == "ask":
        hook = approvals.settings_flag(approvals_dir, agent, ROOT, sys.executable, spend=spend)
    elif gated and provider == "claude":
        hook = approvals.settings_flag(
            approvals_dir, agent, ROOT, sys.executable, mode="scope", spend=spend
        )
    return [
        binary,
        flag,
        entry["id"],
        *(["--model", model] if model else []),
        *approvals.merge_settings([*perms, *hook]),
        *vault_dir,
        *(["--mcp-config", json.dumps({"mcpServers": servers})] if servers else []),
        # Each switched-on plugin (D.07): its skills, commands, helpers and tool servers.
        *[part for d in ([] if block_tools else plugin_dirs or []) for part in ("--plugin-dir", d)],
        *(["--allowedTools", *allowed] if allowed else []),
        # The hive is where the agent writes its outbox, so it is a folder the agent may write to.
        "--add-dir",
        str(HIVE_DIR),
        "--disallowedTools",
        *rules,
        # A fenced shell: no delete, move, git, network or privilege commands, and none that names the app folder.
        # The patterns are best effort; the sandbox is the real fence. The main agent has the fenced shell
        # either way. A normal agent has it only with `shell` (which also means it runs in the sandbox).
        *(
            [f"Bash({cmd}:*)" for cmd in (SANDBOX_SHELL_DENIED if shell else SHELL_DENIED)]
            + [f"Bash(* {ROOT}*)"]
            if agent == "hippoherman" or shell
            else ["Bash"]
        ),
        *brief,
    ]
