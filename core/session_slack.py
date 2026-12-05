"""Slack over Socket Mode: the methods the app calls, and the delivery loop's tick (K.13, plan 7.25).

Off until both tokens are saved and the user turns it on (`slack_enable`). Changing a token stops the connection and
switches it off again, so the new tokens are tested before anything runs. Tokens go to the keychain only.
"""

import logging
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

from keyring.errors import KeyringError

from ai import keys, network
from core import added_agents, slack_socket
from core.session_shared import KEYCHAIN_MISSING
from core.settings import save_slack_user_ids

APP_KEY = "slack-app-token"
BOT_KEY = "slack-bot-token"
RETRY_S = 60  # how long to wait before a failed connection is tried again
OLD_BOT_KEY = (
    "slack-bot"  # the retired polling bridge's bot token; moved to BOT_KEY once, then cleared
)
log = logging.getLogger(__name__)


def _outbound() -> None:
    if network.mode() not in ("converse", "open"):
        raise ValueError(
            f"The network is {network.mode().capitalize()}, so Slack cannot be reached. "
            "Change it in Settings, Agents."
        )


def _has(name: str) -> bool:
    try:
        return keys.get_key(name) is not None
    except KeyringError:
        return False


def _move_old_bot_token() -> None:
    """Carry the bot token of the retired polling bridge over to the Socket Mode bot token, then clear the old one.

    A bot token already saved for Socket Mode is kept as it is. A keychain problem is logged and tried again later.
    """
    try:
        old = keys.get_key(OLD_BOT_KEY)
        if not old:
            return
        if keys.get_key(BOT_KEY) is None:
            keys.set_key(BOT_KEY, old)
        keys.clear_key(OLD_BOT_KEY)
    except KeyringError:
        log.warning(
            "Could not move the old Slack bot token: the keychain is not reachable", exc_info=True
        )


class SlackSocketPart:
    hive_path: Path
    agents_path: Path

    def _slack_socket_bridge(self) -> slack_socket.Bridge:
        if "_slack_socket" not in self.__dict__:
            agents = self.agents_path

            def known() -> set[str]:
                return {slack_socket.ORCHESTRATOR} | {
                    str(a["id"]) for a in added_agents.load(agents) if a.get("id")
                }

            self.__dict__["_slack_socket"] = slack_socket.Bridge(
                self.hive_path,
                known,
                self.__dict__.get("_slack_socket_web", slack_socket.web_client),
                self.__dict__.get("_slack_socket_open", slack_socket.socket_client),
                lambda: set(self.settings.slack_allowed_user_ids),
            )
        return self.__dict__["_slack_socket"]  # type: ignore[no-any-return]

    def _slack_socket_tokens(self) -> tuple[str, str]:
        _move_old_bot_token()
        try:
            app, bot = keys.get_key(APP_KEY), keys.get_key(BOT_KEY)
        except KeyringError as error:
            raise ValueError(KEYCHAIN_MISSING) from error
        if not app or not bot:
            raise ValueError("Save both Slack tokens first: the app token and the bot token.")
        return app, bot

    def _slack_socket_connect(self) -> None:
        """Open the socket with the saved tokens, after checking them with Slack. Raises ValueError."""
        _outbound()
        app, bot = self._slack_socket_tokens()
        who = slack_socket.check_tokens(
            app, bot, self.__dict__.get("_slack_socket_web", slack_socket.web_client)
        )
        try:
            self._slack_socket_bridge().start(app, bot)
        except OSError as error:
            raise ValueError("Could not reach Slack. Check the network and try again.") from error
        self._extras_save(slack_socket_team=who["team"], slack_socket_bot=who["bot"])

    def slack_socket_status(self) -> dict[str, Any]:
        _move_old_bot_token()
        saved = self._extras()
        bridge = self.__dict__.get("_slack_socket")
        return {
            "app_token": _has(APP_KEY),
            "bot_token": _has(BOT_KEY),
            "on": bool(saved.get("slack_socket_on")),
            "connected": bool(bridge and bridge.running),
            "team": str(saved.get("slack_socket_team") or ""),
            "bot": str(saved.get("slack_socket_bot") or ""),
            "error": str(self.__dict__.get("slack_socket_error", "")),
            "allowed_user_ids": list(self.settings.slack_allowed_user_ids),
            "forwarded": bridge.forwarded if bridge else 0,
            "answered": bridge.answered if bridge else 0,
        }

    def slack_allowlist_set(self, request: dict[str, Any]) -> dict[str, Any]:
        ids = request.get("user_ids")
        self.settings = replace(
            self.settings,
            slack_allowed_user_ids=save_slack_user_ids(ids, self.settings_path),
        )
        self.note("setting", text="updated Slack allowed user ids")
        return self.slack_socket_status()

    def slack_set_tokens(self, request: dict[str, Any]) -> dict[str, Any]:
        """Save or replace either token. An empty value clears that token. Nothing is sent to Slack here."""
        changed = False
        for field, name, check in (
            ("app_token", APP_KEY, slack_socket.check_app_token),
            ("bot_token", BOT_KEY, slack_socket.check_bot_token),
        ):
            if field not in request:
                continue
            raw = request.get(field)
            value = str(raw or "").strip()
            try:
                if value:
                    keys.set_key(name, check(value))
                else:
                    keys.clear_key(name)
            except KeyringError as error:
                raise ValueError(KEYCHAIN_MISSING) from error
            changed = True
        if changed:
            self._slack_socket_bridge().stop()
            self._extras_save(slack_socket_on=False, slack_socket_team="", slack_socket_bot="")
            self.slack_socket_error = ""
        return self.slack_socket_status()

    def slack_test(self) -> dict[str, Any]:
        """Ask Slack whether the saved tokens work. Shows the team and the bot's name; changes nothing else."""
        _outbound()
        app, bot = self._slack_socket_tokens()
        who = slack_socket.check_tokens(
            app, bot, self.__dict__.get("_slack_socket_web", slack_socket.web_client)
        )
        self._extras_save(slack_socket_team=who["team"], slack_socket_bot=who["bot"])
        return {**self.slack_socket_status(), "ok": True}

    def slack_enable(self) -> dict[str, Any]:
        self.slack_socket_error = ""
        try:
            self._slack_socket_connect()
        except ValueError as error:
            self._extras_save(slack_socket_on=False)
            self.slack_socket_error = str(error)
            raise
        self._extras_save(slack_socket_on=True)
        return self.slack_socket_status()

    def slack_disable(self) -> dict[str, Any]:
        self._slack_socket_bridge().stop()
        self._extras_save(slack_socket_on=False)
        self.slack_socket_error = ""
        return self.slack_socket_status()

    def slack_socket_tick(self) -> None:
        """Called by the delivery loop: keeps the socket up while switched on, and posts agent answers. Never raises."""
        if not self._extras().get("slack_socket_on"):
            return
        bridge = self._slack_socket_bridge()
        try:
            if not bridge.running:
                if time.time() - self.__dict__.get("slack_socket_last", 0.0) < RETRY_S:
                    return
                self.slack_socket_last = time.time()
                self._slack_socket_connect()
            if bridge.deliver():
                self.changed("inbox")
            self.slack_socket_error = ""
        except ValueError as error:
            self.slack_socket_error = str(error)
        except (
            Exception
        ) as error:  # the delivery loop must survive; the error is shown on the Slack card
            self.slack_socket_error = f"Slack stopped: {error}"
            bridge.stop()
            self.slack_socket_last = time.time()
