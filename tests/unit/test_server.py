"""The local API: security checks, the WebSocket protocol, confirmations, and shared turns."""

from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession
from starlette.websockets import WebSocketDisconnect

from jarvis import __version__
from jarvis.core.channel import FirstAnswerChannel
from jarvis.core.events import ToolCallStarted
from jarvis.server.app import create_server
from jarvis.server.hub import WebChannel, WebHub, event_message
from jarvis.server.runtime import Runtime
from tests.conftest import Hang, Harness, MakeApp, reply

TOKEN = "per-launch-token"
HOSTS = ("testserver", "127.0.0.1", "localhost")


@contextmanager
def served(make_app: MakeApp, script: Any = ()) -> Iterator[tuple[TestClient, Harness]]:
    hub = WebHub()
    h = make_app(script, channel=FirstAnswerChannel(WebChannel(hub)))
    runtime = Runtime(h.app, hub)
    with TestClient(create_server(runtime, token=TOKEN, hosts=HOSTS)) as client:
        yield client, h


def tab(client: TestClient, token: str = TOKEN, origin: str | None = None) -> Any:
    headers = {"origin": origin} if origin is not None else {}
    return client.websocket_connect(f"/ws?token={token}", headers=headers)


def until(ws: WebSocketTestSession, kind: str, limit: int = 40) -> list[dict[str, Any]]:
    """Messages up to and including the first of `kind`."""
    seen: list[dict[str, Any]] = []
    for _ in range(limit):
        message: dict[str, Any] = ws.receive_json()
        seen.append(message)
        if message["type"] == kind:
            return seen
    raise AssertionError(f"no {kind} in {[m['type'] for m in seen]}")


def test_health_says_only_what_and_which_version(make_app: MakeApp) -> None:
    with served(make_app) as (client, _):
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json() == {"name": "jarvis", "version": __version__}
        assert health.headers["x-content-type-options"] == "nosniff"
        assert health.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("path", ["/", "/static/app.js", "/docs", "/openapi.json"])
def test_there_is_no_page(make_app: MakeApp, path: str) -> None:
    with served(make_app) as (client, _):
        assert client.get(path).status_code == 404


def test_other_host_names_are_refused(make_app: MakeApp) -> None:
    with served(make_app) as (client, _):
        assert client.get("/health", headers={"host": "evil.example"}).status_code == 400


@pytest.mark.parametrize("origin", ["https://evil.example", "http://127.0.0.1:8765", "null"])
def test_browsers_cannot_reach_the_api(make_app: MakeApp, origin: str) -> None:
    with served(make_app) as (client, _):
        assert client.get("/health", headers={"origin": origin}).status_code == 403


@pytest.mark.parametrize("origin", ["http://evil.example", "http://127.0.0.1:8765", "null", ""])
def test_websockets_from_browsers_are_refused(make_app: MakeApp, origin: str) -> None:
    with (
        served(make_app) as (client, h),
        pytest.raises(WebSocketDisconnect) as refused,
        tab(client, origin=origin) as ws,
    ):
        ws.receive_json()
    assert refused.value.code == 1008
    assert h.llm.requests == []


@pytest.mark.parametrize("token", ["old-token", ""])
def test_a_wrong_or_missing_token_is_refused(make_app: MakeApp, token: str) -> None:
    with (
        served(make_app) as (client, h),
        pytest.raises(WebSocketDisconnect) as refused,
        tab(client, token=token) as ws,
    ):
        ws.receive_json()
    assert refused.value.code == 1008
    assert h.llm.requests == []


def test_hello_then_a_typed_command(make_app: MakeApp, launched: list) -> None:
    script = [reply("", ("open_app", {"name": "notepad"})), reply("Notepad is open.")]
    with served(make_app, script) as (client, h), tab(client) as ws:
        hello = ws.receive_json()
        assert hello["type"] == "hello"
        assert hello["voice"]["enabled"] is False
        ws.send_json({"type": "command", "text": "could you get notepad up"})
        messages = until(ws, "turn_finished")
    kinds = [m["type"] for m in messages]
    assert kinds[0] == "turn_started"
    assert {"tool_call_started", "tool_call_finished", "assistant_message"} <= set(kinds)
    assert messages[0]["source"] == "web"
    reply_message = next(m for m in messages if m["type"] == "assistant_message")
    assert reply_message["text"] == "Notepad is open."
    assert [entry.name for entry in launched] == ["Notepad"]
    assert h.app.history.recent()[0]["source"] == "web"


@pytest.mark.parametrize(("approved", "opened"), [(False, False), (True, True), ("yes", False)])
def test_confirmation_card(make_app: MakeApp, launched: list, approved: Any, opened: bool) -> None:
    script = [reply("", ("open_app", {"name": "spotify"})), reply("ok")]
    with served(make_app, script) as (client, h), tab(client) as ws:
        ws.receive_json()
        ws.send_json({"type": "command", "text": "open spotify"})
        card = until(ws, "confirmation_requested")[-1]
        assert card["request"]["summary"] == "Open Spotify"
        ws.send_json(
            {"type": "confirm", "request_id": card["request"]["request_id"], "approved": approved}
        )
        messages = until(ws, "turn_finished")
    resolved = next(m for m in messages if m["type"] == "confirmation_resolved")
    assert resolved["decision"] == ("confirmed" if opened else "denied")  # only true approves
    assert resolved["via"] == "web"
    assert bool(launched) is opened
    assert h.audit()[0]["confirmed_via"] == ("web" if opened else None)


def test_a_new_tab_sees_the_open_card_and_can_answer(make_app: MakeApp, launched: list) -> None:
    script = [reply("", ("open_app", {"name": "spotify"})), reply("ok")]
    with served(make_app, script) as (client, _), tab(client) as first:
        first.receive_json()
        first.send_json({"type": "command", "text": "open spotify"})
        until(first, "confirmation_requested")
        with tab(client) as second:
            hello = second.receive_json()
            (card,) = hello["open"]
            assert card["type"] == "confirmation_requested"
            second.send_json(
                {"type": "confirm", "request_id": card["request"]["request_id"], "approved": True}
            )
            until(second, "turn_finished")
        until(first, "turn_finished")  # the first tab saw it all too
    assert [entry.name for entry in launched] == ["Spotify"]


def test_the_next_command_runs_beside_a_slow_one_and_stop_cancels(
    make_app: MakeApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("jarvis.core.agent.PATIENCE_S", 0.05)
    with served(make_app, [Hang()]) as (client, h), tab(client) as ws:
        ws.receive_json()
        ws.send_json({"type": "command", "text": "think hard"})
        until(ws, "turn_started")
        ws.send_json({"type": "command", "text": "tell me a joke"})
        assert [task["name"] for task in until(ws, "tasks_changed")[-1]["tasks"]] == ["think hard"]
        assert until(ws, "turn_finished")[-1]["status"] == "ok"
        with tab(client) as other:
            assert other.receive_json()["tasks"] == ["think hard"]
        ws.send_json({"type": "stop"})
        finished = until(ws, "turn_finished")[-1]
        assert until(ws, "tasks_changed")[-1]["tasks"] == []
    assert finished["status"] == "cancelled"
    assert len(h.app.history.recent()) == 2


def test_questions_are_answered_from_the_page(make_app: MakeApp) -> None:
    script = [
        reply("", ("ask_user", {"question": "Which one?", "options": ["Spotify", "Notepad"]})),
        reply("ok"),
    ]
    with served(make_app, script) as (client, h), tab(client) as ws:
        ws.receive_json()
        ws.send_json({"type": "command", "text": "open the music thing"})
        question = until(ws, "question")[-1]
        assert question["options"] == ["Spotify", "Notepad"]
        ws.send_json({"type": "answer", "question_id": question["question_id"], "text": "Spotify"})
        until(ws, "question_closed")
        until(ws, "turn_finished")
    assert h.audit()[0]["result_json"] == '{"answer": "Spotify"}'


def test_voice_turns_show_up_live(make_app: MakeApp) -> None:
    script = [reply("", ("open_app", {"name": "notepad"})), reply("Opened.")]
    with served(make_app, script) as (client, h), tab(client) as ws:
        ws.receive_json()
        assert client.portal is not None
        client.portal.call(h.app.agent.run_turn, "open notepad", "voice")
        messages = until(ws, "turn_finished")
    assert messages[0] == {
        "type": "turn_started",
        "turn_id": messages[0]["turn_id"],
        "text": "open notepad",
        "source": "voice",
    }


def test_audit_mic_and_bad_requests(make_app: MakeApp) -> None:
    script = [reply("", ("open_app", {"name": "notepad"})), reply("ok")]
    with served(make_app, script) as (client, _), tab(client) as ws:
        ws.receive_json()
        ws.send_json({"type": "command", "text": "open notepad"})
        until(ws, "turn_finished")
        ws.send_json({"type": "audit"})
        (row,) = until(ws, "audit")[-1]["rows"]
        assert row["tool"] == "open_app"
        ws.send_json({"type": "mic", "on": True})
        assert until(ws, "error")[-1]["message"] == "Voice is off in this session."
        ws.send_text("not json")
        assert until(ws, "error")[-1]["message"] == "Messages must be JSON."
        ws.send_json({"type": "format_disk"})
        assert "Unknown request" in until(ws, "error")[-1]["message"]


NESTED = "[" * 200_000
ODD = [
    NESTED,
    '{"type": ' + "9" * 5000 + "}",
    "null",
    "[1, 2]",
    "",
    '{"type": ["command"]}',
    '{"type": "command", "text": {"a": 1}}',
    '{"type": "confirm", "request_id": 5, "approved": true}',
    '{"type": "answer", "question_id": null, "text": null}',
    '{"type": "contact_add", "name": {"a": 1}, "phone": [1], "aliases": [[1], {"b": 2}]}',
    '{"type": "contact_add", "name": "A", "phone": "1", "aliases": "abc"}',
    '{"type": "contact_remove", "id": {"x": 1}}',
    '{"type": "contact_import", "text": ["BEGIN:VCARD"]}',
    '{"type": "app_allow", "name": {"a": 1}, "what": ["open"], "on": "yes"}',
    '{"type": "phone_remove", "id": ["1"]}',
    '{"type": "setup", "start": {"a": 1}}',
    json.dumps({"type": "command", "text": "x" * 3_000_000}),
]


@pytest.mark.parametrize("raw", ODD, ids=range(len(ODD)))
def test_no_message_ends_the_connection(make_app: MakeApp, raw: str) -> None:
    with served(make_app, [reply("ok")] * 2) as (client, _), tab(client) as ws:
        ws.receive_json()
        ws.send_text(raw)
        ws.send_json({"type": "audit"})
        assert until(ws, "audit")[-1]["rows"] == []


def test_bytes_are_refused_and_the_connection_stays(make_app: MakeApp) -> None:
    with served(make_app) as (client, _), tab(client) as ws:
        ws.receive_json()
        ws.send_bytes(b"\x00\xff")
        assert until(ws, "error")[-1]["message"] == "Messages must be JSON."
        ws.send_json({"type": "audit"})
        until(ws, "audit")


def test_a_request_that_fails_leaves_the_connection_open(
    make_app: MakeApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(self: Runtime) -> None:
        raise sqlite3.OperationalError("database is locked")

    with served(make_app) as (client, _), tab(client) as ws:
        until(ws, "hello")
        monkeypatch.setattr(Runtime, "contacts_message", broken)
        ws.send_json({"type": "contacts"})
        assert until(ws, "error")[-1]["message"] == "That did not work. The log has more."
        ws.send_json({"type": "command", "text": "what is 12 times 12"})
        assert "144" in str(until(ws, "turn_finished"))


def test_a_client_that_fell_behind_is_cut_off_so_it_connects_again(
    make_app: MakeApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    hub = WebHub()
    monkeypatch.setattr("jarvis.server.hub.MAX_QUEUE", 5)
    app = create_server(Runtime(make_app().app, hub), token=TOKEN, hosts=HOSTS)
    with TestClient(app) as client, tab(client) as ws:
        ws.receive_json()
        assert client.portal is not None
        client.portal.call(lambda: [hub.broadcast({"type": "note"}) for _ in range(20)])
        with pytest.raises(WebSocketDisconnect) as gone:
            until(ws, "never")
    assert gone.value.code == 1013
    assert hub.client_count == 0


@pytest.mark.parametrize(
    "text",
    [
        "say hello \\ud83d",
        "open \\u0000 the door",
        "\\u001b[31mhello",
        "\\u202ehello",
        "?!.,;:",
        "'; DROP TABLE command_history; --",
        "%s %d %(a)s {0} ${1}",
        "a" * 2000,
        "a" + "\\u0301" * 1500,
    ],
)
def test_any_text_gets_an_answer_and_is_remembered(make_app: MakeApp, text: str) -> None:
    with served(make_app, [reply("ok")] * 2) as (client, h), tab(client) as ws:
        ws.receive_json()
        ws.send_text('{"type": "command", "text": "' + text + '"}')
        assert until(ws, "turn_finished")[-1]["status"] == "ok"
        ws.send_json({"type": "audit"})
        until(ws, "audit")
        assert len(h.app.history.recent()) == 1


def test_events_keep_their_fields() -> None:
    event = ToolCallStarted(
        turn_id="t", call_id="c", tool="weather", args={"day": "today"}, risk="safe"
    )
    assert event_message(event) == {
        "type": "tool_call_started",
        "turn_id": "t",
        "call_id": "c",
        "tool": "weather",
        "args": {"day": "today"},
        "risk": "safe",
    }


def test_contacts_can_be_added_listed_imported_and_removed(make_app: MakeApp) -> None:
    with served(make_app) as (client, h), tab(client) as ws:
        until(ws, "hello")
        ws.send_json({"type": "contacts"})
        assert until(ws, "contacts")[-1]["contacts"] == []
        ws.send_json(
            {"type": "contact_add", "name": "Amma", "phone": "+91 98765 43210", "aliases": ["Mom"]}
        )
        added = until(ws, "contacts")[-1]
        assert (added["note"], added["added"], added["error"]) == ("Added Amma.", True, False)
        assert added["contacts"][0]["phone"] == "+919876543210"
        ws.send_json({"type": "contact_add", "name": "Amma", "phone": "+91 98765 43211"})
        refused = until(ws, "contacts")[-1]
        assert refused["error"] is True
        assert "already" in refused["note"]
        vcf = "BEGIN:VCARD\nFN:Ravi\nTEL;CELL:+91 90000 00001\nEND:VCARD\n"
        ws.send_json({"type": "contact_import", "text": vcf})
        assert until(ws, "contacts")[-1]["note"] == "Imported 1 contacts."
        amma = h.app.services.contacts.named("Amma")
        ws.send_json({"type": "contact_remove", "id": amma.id})
        assert [c["name"] for c in until(ws, "contacts")[-1]["contacts"]] == ["Ravi"]


def test_contact_requests_are_size_limited(make_app: MakeApp) -> None:
    with served(make_app) as (client, h), tab(client) as ws:
        until(ws, "hello")
        ws.send_json({"type": "contact_add", "name": "A", "phone": "+91 1", "aliases": "Mom"})
        assert until(ws, "contacts")[-1]["error"] is True
        ws.send_json({"type": "contact_import", "text": "x" * 2_000_001})
        assert until(ws, "contacts")[-1]["note"] == "That file is too large."
        assert h.app.services.contacts.all() == []


@pytest.mark.parametrize("speak", [True, False])
def test_typed_replies_are_spoken_when_asked(make_app: MakeApp, speak: bool) -> None:
    hub = WebHub()
    h = make_app(
        [reply("Hello there.")],
        channel=FirstAnswerChannel(WebChannel(hub)),
        overrides={"server": {"speak_replies": speak}},
    )
    runtime = Runtime(h.app, hub)
    server = create_server(runtime, token=TOKEN, hosts=HOSTS)
    with TestClient(server) as client, tab(client) as ws:
        ws.receive_json()
        ws.send_json({"type": "command", "text": "say hi"})
        until(ws, "turn_finished")
        for _ in range(50):
            if h.tts.spoken or not speak:
                break
            time.sleep(0.02)
    assert h.tts.spoken == (["Hello there."] if speak else [])
