"""Slack over Socket Mode (K.13): tokens, inbound routing, replies in the thread, and the session methods.

Every Slack call goes to a fake, so no test touches the network."""

from pathlib import Path
from typing import Any

import pytest
from slack_sdk.errors import SlackApiError

from core import inbox, slack_socket

APP = "xapp" + "-1-A0123456789-0123456789012-abcdefabcdefabcdef"
BOT = "xoxb" + "-1234567890-1234567890123-abcdefabcdefabcdefabcdef"
BOT_ID = "UBOT0001"


class FakeWeb:
    """Slack's Web API for one token: the bot's identity, posted replies, and a refusal when asked."""

    def __init__(self, token: str = BOT) -> None:
        self.token = token
        self.posts: list[dict[str, str]] = []

    def auth_test(self) -> dict[str, str]:
        if self.token.startswith("xoxb-bad"):
            raise SlackApiError("auth", {"ok": False, "error": "invalid_auth"})
        return {"user_id": BOT_ID, "user": "hippo", "team": "Acme"}

    def apps_connections_open(self) -> dict[str, bool]:
        return {"ok": True}

    def chat_postMessage(self, **kwargs: str) -> dict[str, bool]:  # noqa: N802 (Slack's own name)
        if kwargs["text"] == "refuse":
            raise SlackApiError("post", {"ok": False, "error": "channel_not_found"})
        self.posts.append(kwargs)
        return {"ok": True}


class FakeSocket:
    def __init__(self, app_token: str, web: object) -> None:
        self.app_token = app_token
        self.socket_mode_request_listeners: list[Any] = []
        self.connected = False
        self.closed = False

    def connect(self) -> None:
        self.connected = True

    def close(self) -> None:
        self.closed = True


def event(**fields: object) -> dict[str, Any]:
    base = {"type": "app_mention", "user": "U1", "channel": "C1234567", "ts": "1700000000.000100"}
    return {"event": {**base, **fields}}


def bridge(tmp_path: Path, agents: set[str] | None = None) -> slack_socket.Bridge:
    return slack_socket.Bridge(
        tmp_path,
        lambda: agents or {"hippoherman"},
        web_factory=FakeWeb,
        socket_factory=FakeSocket,
        allowed_users=lambda: {"U1"},
    )


def test_tokens_must_have_the_right_prefix() -> None:
    assert slack_socket.check_app_token(f" {APP} ") == APP
    assert slack_socket.check_bot_token(BOT) == BOT
    with pytest.raises(ValueError, match="xapp-"):
        slack_socket.check_app_token(BOT)
    with pytest.raises(ValueError, match="xoxb-"):
        slack_socket.check_bot_token(APP)


def test_both_tokens_are_checked_with_slack() -> None:
    who = slack_socket.check_tokens(APP, BOT, FakeWeb)
    assert who == {"team": "Acme", "bot": "hippo", "bot_id": BOT_ID}
    with pytest.raises(ValueError, match="did not take the token"):
        slack_socket.check_tokens(APP, "xoxb-bad-0123456789012345678901", FakeWeb)


def test_a_mention_becomes_an_inbox_message_to_the_orchestrator(tmp_path: Path) -> None:
    hub = bridge(tmp_path)
    hub.bot_user_id = BOT_ID
    routed = hub.receive(event(text=f"<@{BOT_ID}> summarise my week"))
    assert routed == {"agent": "hippoherman", "work": "slack-socket:C1234567:1700000000.000100"}
    ((_, message),) = inbox.pending(tmp_path, "hippoherman")
    assert message["work"] == routed["work"]
    assert "summarise my week" in message["body"] and BOT_ID not in message["body"]


def test_a_direct_message_is_answered_and_a_named_agent_gets_it(tmp_path: Path) -> None:
    hub = bridge(tmp_path, {"hippoherman", "ada"})
    hub.bot_user_id = BOT_ID
    routed = hub.receive(
        event(type="message", channel="D7654321", channel_type="im", text="Ada: check the plan")
    )
    assert routed is not None and routed["agent"] == "ada"
    ((_, message),) = inbox.pending(tmp_path, "ada")
    assert "check the plan" in message["body"] and "Ada:" not in message["body"]


def test_other_events_are_ignored(tmp_path: Path) -> None:
    hub = bridge(tmp_path)
    hub.bot_user_id = BOT_ID
    assert hub.receive(event(type="message", channel="C1234567", text="chatter")) is None
    assert hub.receive(event(text="from the bot", user=BOT_ID)) is None
    assert hub.receive(event(text="edited", subtype="message_changed")) is None
    assert hub.receive(event(text="a bot", bot_id="B1")) is None
    assert hub.forwarded == 0


def test_unknown_slack_users_are_refused_by_default(tmp_path: Path) -> None:
    hub = slack_socket.Bridge(tmp_path, lambda: {"hippoherman"})
    hub.bot_user_id = BOT_ID
    assert hub.receive(event(text="run this")) is None
    assert hub.forwarded == 0


def test_the_agent_answer_is_posted_in_the_same_thread(tmp_path: Path) -> None:
    hub = bridge(tmp_path)
    web = FakeWeb()
    hub._web = web  # the connection a start() would have made
    inbox.send(
        tmp_path,
        "ada",
        inbox.USER,
        "Re",
        "Here is the summary.",
        work="slack-socket:C1234567:1700000000.000100",
    )
    inbox.send(tmp_path, "ada", inbox.USER, "Other", "not Slack", work="work-7")
    assert hub.deliver() == 1
    assert web.posts == [
        {"channel": "C1234567", "thread_ts": "1700000000.000100", "text": "Here is the summary."}
    ]
    assert [m["work"] for _, m in inbox.pending(tmp_path, inbox.USER)] == ["work-7"]


def test_a_refused_reply_is_marked_failed_not_retried(tmp_path: Path) -> None:
    hub = bridge(tmp_path)
    hub._web = FakeWeb()
    inbox.send(
        tmp_path, "ada", inbox.USER, "Re", "refuse", work="slack-socket:C1234567:1700000000.000100"
    )
    assert hub.deliver() == 0
    assert hub.deliver() == 0
    assert hub.answered == 0 and hub._web.posts == []


def test_start_and_stop_open_and_close_one_socket(tmp_path: Path) -> None:
    hub = bridge(tmp_path)
    hub.start(APP, BOT)
    assert hub.running and hub.bot_user_id == BOT_ID
    client = hub._client
    assert client.connected and client.socket_mode_request_listeners == [hub._listen]
    hub.stop()
    assert not hub.running and client.closed


@pytest.fixture
def session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    import core.__main__ as sidecar
    import core.session_slack as slack_mixin
    from core.settings import Settings

    store: dict[str, str] = {}
    monkeypatch.setattr(slack_mixin.keys, "get_key", store.get)
    monkeypatch.setattr(
        slack_mixin.keys, "set_key", lambda name, value: store.__setitem__(name, value)
    )
    monkeypatch.setattr(slack_mixin.keys, "clear_key", lambda name: store.pop(name, None))
    monkeypatch.setattr(slack_mixin.network, "mode", lambda: "open")
    made = sidecar.Session(tmp_path, Settings())
    made._slack_socket_web = FakeWeb  # type: ignore[attr-defined]
    made._slack_socket_open = FakeSocket  # type: ignore[attr-defined]
    made.store = store  # type: ignore[attr-defined]
    return made


def test_enable_is_refused_until_both_tokens_are_saved(session: Any) -> None:
    with pytest.raises(ValueError, match="Save both Slack tokens"):
        session.dispatch({"method": "slack_enable"})
    session.dispatch({"method": "slack_set_tokens", "app_token": APP})
    with pytest.raises(ValueError, match="Save both Slack tokens"):
        session.dispatch({"method": "slack_enable"})
    status = session.dispatch({"method": "slack_status"})
    assert status["app_token"] is True and status["bot_token"] is False and status["on"] is False


def test_tokens_are_saved_tested_and_never_shown(session: Any) -> None:
    session.dispatch({"method": "slack_set_tokens", "app_token": APP, "bot_token": BOT})
    status = session.dispatch({"method": "slack_enable"})
    assert status["on"] is True and status["connected"] is True
    assert status["team"] == "Acme" and status["bot"] == "hippo"
    assert session.store == {"slack-app-token": APP, "slack-bot-token": BOT}
    shown = repr(session.dispatch({"method": "slack_status"})) + repr(
        session.dispatch({"method": "slack_test"})
    )
    assert APP not in shown and BOT not in shown


def test_changing_a_token_switches_slack_off(session: Any) -> None:
    session.dispatch({"method": "slack_set_tokens", "app_token": APP, "bot_token": BOT})
    session.dispatch({"method": "slack_enable"})
    status = session.dispatch({"method": "slack_set_tokens", "bot_token": ""})
    assert status["bot_token"] is False and status["on"] is False and status["connected"] is False
    assert "slack-bot-token" not in session.store


def test_a_bad_bot_token_is_refused_by_slack_and_slack_stays_off(session: Any) -> None:
    bad = "xoxb-bad-0123456789012345678901"
    session.dispatch({"method": "slack_set_tokens", "app_token": APP, "bot_token": bad})
    with pytest.raises(ValueError, match="did not take the token"):
        session.dispatch({"method": "slack_enable"})
    assert session.dispatch({"method": "slack_status"})["on"] is False


def test_disable_stops_the_socket_and_keeps_the_tokens(session: Any) -> None:
    session.dispatch({"method": "slack_set_tokens", "app_token": APP, "bot_token": BOT})
    session.dispatch({"method": "slack_enable"})
    status = session.dispatch({"method": "slack_disable"})
    assert status["on"] is False and status["connected"] is False
    assert status["app_token"] is True and status["bot_token"] is True


def test_the_retired_polling_methods_answer_with_the_socket_mode_message(session: Any) -> None:
    for method in ("slack_connect", "slack_set", "slack_state", "slack_disconnect"):
        with pytest.raises(ValueError, match="Slack now uses Socket Mode: use slack_set_tokens"):
            session.dispatch(
                {"method": method, "token": "x", "channels": [], "agent": "a", "on": False}
            )
    with pytest.raises(ValueError, match="Socket Mode"):
        session.dispatch({"method": "slack_conversations"})


def test_the_old_bot_token_moves_to_socket_mode_once_and_is_cleared(session: Any) -> None:
    import core.session_slack as slack_mixin

    old = "xoxb-" + "9" * 30
    session.store[slack_mixin.OLD_BOT_KEY] = old
    status = session.dispatch({"method": "slack_status"})
    assert status["bot_token"] is True and status["app_token"] is False
    assert session.store == {slack_mixin.BOT_KEY: old}

    # A bot token already saved for Socket Mode is kept; the old one is only cleared.
    session.store[slack_mixin.OLD_BOT_KEY] = "xoxb-" + "8" * 30
    session.dispatch({"method": "slack_status"})
    assert (
        session.store[slack_mixin.BOT_KEY] == old and slack_mixin.OLD_BOT_KEY not in session.store
    )


def test_the_connector_row_reads_the_socket_mode_status() -> None:
    from core import connectors

    off = {"app_token": True, "bot_token": True, "connected": False, "on": False}
    assert connectors.slack(off)["state"] == "Not connected"
    assert connectors.slack({"app_token": False, "bot_token": True})["state"] == "Needs setup"
    on = {**off, "connected": True, "team": "Acme"}
    row = connectors.slack(on)
    assert row["state"] == "Connected" and "Acme" in row["reason"]
    assert connectors.slack({**on, "error": "Slack said: invalid_auth."})["state"] == "Error"
    assert APP not in str(connectors.slack({**on, "error": "x"}))
