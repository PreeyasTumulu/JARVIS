"""Your phone, linked to this PC (ADR-184)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import socket
import ssl
from base64 import urlsafe_b64encode
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from jarvis.core.fast_path import fast_call
from jarvis.link import keys
from jarvis.link import server as door
from jarvis.link import service as module
from jarvis.link.keys import CODE_S, Invitation, Phones, certificate
from jarvis.link.server import MAX_BODY, MAX_TOKENS, only_words
from jarvis.link.service import ASKS, LinkError, PhoneLink, for_phones, on_this_pc
from jarvis.tools.base import Risk
from jarvis.tools.catalog import build_registry
from tests.conftest import Hang, Harness, MakeApp, reply

Json = dict[str, Any]


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


class Pc:
    """A PC that listens only to this computer, and a phone that knows its certificate."""

    def __init__(self, h: Harness) -> None:
        self.h = h
        self.model: list[Json] = []
        self.changes = 0
        self.linked: list[str] = []
        h.app.settings.link.port = free_port()
        prefs = h.app.services.prefs
        assert prefs is not None
        self.link = PhoneLink(
            h.app,
            prefs,
            changed=self._changed,
            linked=self.linked.append,
            http=httpx.AsyncClient(transport=httpx.MockTransport(self._ollama)),
            host="127.0.0.1",
        )
        h.app.services.link = self.link
        self.token = ""

    def _changed(self) -> None:
        self.changes += 1

    def _ollama(self, request: httpx.Request) -> httpx.Response:
        self.model.append({"url": str(request.url), **json.loads(request.content)})
        return httpx.Response(200, json={"choices": [{"message": {"content": "Four."}}]})

    def invited(self) -> dict[str, str]:
        link = self.link.state()["code"]["link"]
        return {k: v[0] for k, v in parse_qs(urlparse(link).query).items()}

    async def send(self, method: str, path: str, **more: Any) -> httpx.Response:
        """As the phone does it: the certificate is taken for its fingerprint alone."""
        anyone = ssl.create_default_context()
        anyone.check_hostname, anyone.verify_mode = False, ssl.CERT_NONE
        headers = more.pop("headers", {"Authorization": f"Bearer {self.token or None}"})
        async with httpx.AsyncClient(verify=anyone, trust_env=False) as phone:
            return await phone.request(
                method,
                f"https://127.0.0.1:{self.h.app.settings.link.port}{path}",
                headers=headers,
                **more,
            )

    async def pair(self, name: str = "Pixel 8") -> Json:
        await self.link.invite()
        answer = await self.send("POST", "/link", json={"code": self.invited()["c"], "name": name})
        assert answer.status_code == 200
        found: Json = answer.json()
        self.token = found["token"]
        return found


@pytest.fixture
async def pcs() -> AsyncIterator[Callable[[Harness], Pc]]:
    made: list[Pc] = []

    def make(h: Harness) -> Pc:
        made.append(Pc(h))
        return made[-1]

    yield make
    for pc in made:
        await pc.link.close()


async def test_a_phone_is_linked_and_asks(make_app: MakeApp, pcs: Callable[[Harness], Pc]) -> None:
    pc = pcs(make_app())
    assert not pc.link.listening
    found = await pc.pair()
    assert found["pc"] == socket.gethostname()
    assert found["port"] == pc.h.app.settings.link.port
    assert pc.linked == ["Pixel 8"]
    hello = await pc.send("GET", "/hello")
    assert hello.status_code == 200
    assert hello.headers["cache-control"] == "no-store"
    answer = await pc.send("POST", "/ask", json={"text": "what is 12 times 12"})
    assert "144" in answer.json()["say"]
    state = pc.link.state()
    assert [one["name"] for one in state["phones"]] == ["Pixel 8"]
    assert state["phones"][0]["seen"]
    assert pc.token not in str(state)


async def test_the_code_in_the_picture(make_app: MakeApp, pcs: Callable[[Harness], Pc]) -> None:
    pc = pcs(make_app())
    await pc.link.invite()
    said = pc.invited()
    with socket.create_connection(("127.0.0.1", int(said["p"]))) as plain:
        anyone = ssl.create_default_context()
        anyone.check_hostname, anyone.verify_mode = False, ssl.CERT_NONE

        def seen() -> bytes:
            with anyone.wrap_socket(plain) as tls:
                return tls.getpeercert(binary_form=True) or b""

        der = await asyncio.to_thread(seen)
    assert said["k"] == urlsafe_b64encode(hashlib.sha256(der).digest()).decode().rstrip("=")
    assert said["a"].split(",") == pc.link.state()["code"]["hosts"]
    assert pc.link.state()["code"]["picture"].startswith("data:image/svg+xml")


async def test_a_code_works_once(make_app: MakeApp, pcs: Callable[[Harness], Pc]) -> None:
    pc = pcs(make_app())
    await pc.link.invite()
    code = pc.invited()["c"]
    assert (await pc.send("POST", "/link", json={"code": "wrong", "name": "x"})).status_code == 403
    assert (await pc.send("POST", "/link", json={"code": "", "name": "x"})).status_code == 403
    first = await pc.send("POST", "/link", json={"code": code, "name": "Pixel"})
    assert first.status_code == 200
    assert (await pc.send("POST", "/link", json={"code": code, "name": "y"})).status_code == 403
    assert len(pc.link.phones.all()) == 1


async def test_a_code_nobody_used_closes_the_door(
    make_app: MakeApp, pcs: Callable[[Harness], Pc], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(keys, "CODE_S", 0.2)
    pc = pcs(make_app())
    await pc.link.invite()
    assert pc.link.listening
    for _ in range(100):
        if not pc.link.listening:
            break
        await asyncio.sleep(0.05)
    assert not pc.link.listening
    assert pc.link.invitation is None


def test_a_code_grows_old() -> None:
    now = [0.0]
    invitation = Invitation(clock=lambda: now[0])
    code = parse_qs(urlparse(invitation.link("PC", ["a"], 1, "k")).query)["c"][0]
    now[0] = CODE_S + 1
    assert invitation.seconds == 0
    assert not invitation.accept(code)


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/hello"),
        ("POST", "/ask"),
        ("POST", "/unlink"),
        ("POST", "/about"),
        ("POST", "/v1/chat/completions"),
    ],
)
async def test_nobody_else_gets_in(
    make_app: MakeApp, pcs: Callable[[Harness], Pc], method: str, path: str
) -> None:
    pc = pcs(make_app())
    await pc.pair()
    for headers in ({}, {"Authorization": "Bearer"}, {"Authorization": "Bearer nope"}):
        assert (await pc.send(method, path, headers=headers)).status_code == 403
    website = {"Authorization": f"Bearer {pc.token}", "Origin": "https://example.com"}
    assert (await pc.send(method, path, headers=website)).status_code == 403
    assert not pc.model


async def test_ending_the_link(make_app: MakeApp, pcs: Callable[[Harness], Pc]) -> None:
    pc = pcs(make_app())
    await pc.pair()
    result = await pc.h.app.agent.run_turn("unlink my phone")
    assert "Pixel 8 is no longer linked" in result.text
    assert pc.link.phones.whose(pc.token) is None
    assert not pc.link.listening  # no phone left, so nothing listens
    result = await pc.h.app.agent.run_turn("which phones are linked")
    assert "No phone is linked" in result.text


async def test_the_phone_ends_it(make_app: MakeApp, pcs: Callable[[Harness], Pc]) -> None:
    pc = pcs(make_app())
    await pc.pair()
    assert (await pc.send("POST", "/unlink", json={})).status_code == 200
    for _ in range(100):
        if not pc.link.listening:
            break
        await asyncio.sleep(0.05)
    assert not pc.link.phones.all()
    assert not pc.link.listening


async def test_your_yes_comes_first(make_app: MakeApp, pcs: Callable[[Harness], Pc]) -> None:
    pc = pcs(make_app())
    pc.h.channel._confirm = False
    await pc.h.app.agent.run_turn("link my phone")
    assert not pc.link.listening
    assert pc.link.invitation is None


async def test_what_a_phone_may_run() -> None:
    allowed = for_phones(build_registry())
    assert {"web_search", "recall", "calendar_events"} <= set(allowed.names())
    for tool in allowed:
        assert tool.risk is Risk.SAFE, tool.name
    gone = {"type_text", "click", "send_whatsapp", "link_phone", "unlink_phone", "update_jarvis"}
    assert not (gone | {"open_app", "read_screen", "ask_user"}) & set(allowed.names())


async def test_the_model_cannot_reach_for_more(
    make_app: MakeApp, pcs: Callable[[Harness], Pc]
) -> None:
    """A tool that is not for phones does not exist for a question from one."""
    pc = pcs(make_app([reply("", ("open_app", {"app_name": "notepad"})), reply("No.")]))
    await pc.pair()
    await pc.send("POST", "/ask", json={"text": "please would you go and start notepad for me"})
    rows = pc.h.audit()
    assert all(row["decision"] != "auto" for row in rows if row["tool"] == "open_app")


async def test_a_yes_is_given_at_the_pc(make_app: MakeApp, pcs: Callable[[Harness], Pc]) -> None:
    h = make_app()
    h.app.settings.safety.tool_risk_overrides = {"tell_time": Risk.CONFIRM}
    pc = pcs(h)
    await pc.pair()
    answer = await pc.send("POST", "/ask", json={"text": "what time is it"})
    assert answer.json()["say"] == ASKS
    assert not h.channel.requests


async def test_the_pcs_own_tasks_stay_its_own(
    make_app: MakeApp, pcs: Callable[[Harness], Pc]
) -> None:
    pc = pcs(make_app())
    before = pc.h.app.services.background
    await pc.pair()
    await pc.send("POST", "/ask", json={"text": "what is 2 plus 2"})
    assert pc.h.app.services.background is before


async def test_the_model_of_this_pc(make_app: MakeApp, pcs: Callable[[Harness], Pc]) -> None:
    pc = pcs(make_app())
    await pc.pair()
    sent = {
        "model": "something-else",
        "messages": [{"role": "user", "content": "2+2?"}, {"role": "tool", "content": "x"}, "y"],
        "tools": [{"type": "function"}],
        "max_tokens": 10**6,
    }
    answer = await pc.send("POST", "/v1/chat/completions", json=sent)
    assert answer.json()["choices"][0]["message"]["content"] == "Four."
    (asked,) = pc.model
    provider = pc.h.app.settings.llm.active()
    assert asked["model"] == provider.model
    assert asked["messages"] == [{"role": "user", "content": "2+2?"}]
    assert asked["max_tokens"] == MAX_TOKENS
    assert "tools" not in asked


async def test_your_screen_stays_out_of_a_cloud(
    make_app: MakeApp, pcs: Callable[[Harness], Pc]
) -> None:
    pc = pcs(make_app())
    await pc.pair()
    pc.h.app.settings.llm.active().base_url = "https://api.example.com/v1"
    answer = await pc.send("POST", "/v1/chat/completions", json={"messages": []})
    assert answer.status_code == 503
    assert not pc.model


@pytest.mark.parametrize(
    ("address", "here"),
    [
        ("http://localhost:11434/v1", True),
        ("http://127.0.0.1:11434/v1", True),
        ("http://[::1]:11434/v1", True),
        ("http://192.168.1.5:11434/v1", False),
        ("https://localhost.example.com/v1", False),
        ("https://api.groq.com/openai/v1", False),
    ],
)
def test_on_this_pc(address: str, here: bool) -> None:
    assert on_this_pc(address) is here


async def test_odd_bodies(make_app: MakeApp, pcs: Callable[[Harness], Pc]) -> None:
    pc = pcs(make_app())
    await pc.pair()
    for body in (b"", b"[]", b"not json", b'"x"', b"{" + b" " * MAX_BODY + b"}"):
        assert (await pc.send("POST", "/ask", content=body)).status_code == 400
    assert (await pc.send("POST", "/ask", json={"text": "  "})).json() == {"say": ""}
    assert only_words({"messages": None, "max_tokens": "9", "temperature": "hot"}) == {
        "messages": [],
        "max_tokens": MAX_TOKENS,
        "temperature": 0.1,
        "stream": False,
    }


async def test_what_jarvis_knows_about_you(make_app: MakeApp, pcs: Callable[[Harness], Pc]) -> None:
    pc = pcs(make_app())
    await pc.pair()
    pc.h.app.services.memory.add("The home address is 12 Lake Road")
    found = await pc.send("POST", "/about", json={"task": "book a cab to my home address"})
    assert found.json()["facts"] == ["The home address is 12 Lake Road"]
    assert (await pc.send("POST", "/about", json={"task": ""})).json() == {"facts": []}


async def test_it_listens_again_after_a_restart(
    make_app: MakeApp, pcs: Callable[[Harness], Pc]
) -> None:
    h = make_app()
    pc = pcs(h)
    await pc.link.start()
    assert not pc.link.listening  # nobody is linked
    await pc.pair()
    token, pin = pc.token, certificate(h.app.settings.data_dir).pin
    await pc.link.close()
    again = pcs(h)
    h.app.settings.link.port = pc.h.app.settings.link.port
    await again.link.start()
    again.token = token
    assert (await again.send("GET", "/hello")).status_code == 200
    assert certificate(h.app.settings.data_dir).pin == pin


async def test_switched_off_or_taken(make_app: MakeApp, pcs: Callable[[Harness], Pc]) -> None:
    pc = pcs(make_app())
    pc.h.app.settings.link.enabled = False
    with pytest.raises(LinkError, match="off in the settings"):
        await pc.link.invite()
    pc.h.app.settings.link.enabled = True
    with socket.socket() as other:
        other.bind(("127.0.0.1", pc.h.app.settings.link.port))
        other.listen()
        result = await pc.h.app.agent.run_turn("link my phone")
        assert "Another program uses port" in result.text


def test_a_phone_is_kept_as_a_hash(make_app: MakeApp) -> None:
    prefs = make_app().app.services.prefs
    assert prefs is not None
    phones = Phones(prefs)
    phone, token = phones.add("  My\n\x00 phone " + "x" * 99)
    assert phone.name.startswith("My phone xxx")
    assert len(phone.name) == 40
    assert token not in str(prefs.get("link.phones"))
    assert phones.whose(token) == phone
    assert phones.add("")[0].name == "Phone"


def test_addresses(monkeypatch: pytest.MonkeyPatch) -> None:
    def own(*_args: object) -> list[Any]:
        return [(0, 0, 0, "", (ip, 0)) for ip in ("192.168.1.7", "100.101.1.2", "10.0.0.9")]

    monkeypatch.setattr(module.socket, "getaddrinfo", own)
    found = module.reachable_at()
    assert "100.101.1.2" in found  # Tailscale
    assert "10.0.0.9" not in found  # a virtual one, such as WSL's
    assert found[-1].endswith(".local")


@pytest.mark.parametrize(
    ("said", "tool"),
    [
        ("link my phone", "link_phone"),
        ("pair my phone", "link_phone"),
        ("which phones are linked", "linked_phones"),
        ("unlink my phone", "unlink_phone"),
    ],
)
def test_the_phrases(said: str, tool: str) -> None:
    found = fast_call(said)
    assert found is not None
    assert found[0] == tool


async def test_a_stranger_cannot_hold_the_door(
    make_app: MakeApp, pcs: Callable[[Harness], Pc], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(door, "BODY_S", 0.1)

    async def slowly() -> AsyncIterator[bytes]:
        yield b'{"code": "'
        await asyncio.sleep(1)
        yield b'x"}'

    pc = pcs(make_app())
    await pc.link.invite()
    assert (await pc.send("POST", "/link", content=slowly())).status_code == 403
    odd = await pc.send("POST", "/link", content=b'{"code": "\\ud800"}')
    assert odd.status_code == 403


@pytest.mark.parametrize(
    ("asked", "given"), [(-1, MAX_TOKENS), (0, MAX_TOKENS), (50, 50), (10**9, MAX_TOKENS)]
)
def test_an_answer_always_ends(asked: int, given: int) -> None:
    assert only_words({"max_tokens": asked})["max_tokens"] == given


@pytest.mark.parametrize(
    "harm",
    [
        lambda crt, key: crt.write_bytes(b""),
        lambda crt, key: key.write_bytes(key.read_bytes()[:60]),
        lambda crt, key: crt.write_bytes(bytes(900)),
        lambda crt, key: key.write_bytes(other_key()),
    ],
    ids=["an empty certificate", "half a key", "zeros", "a key of something else"],
)
async def test_a_damaged_certificate_is_made_again(
    make_app: MakeApp, pcs: Callable[[Harness], Pc], harm: Callable[[Path, Path], object]
) -> None:
    pc = pcs(make_app())
    folder = pc.h.app.settings.data_dir
    before = certificate(folder)
    assert certificate(folder).pin == before.pin
    harm(before.file, before.key)
    await pc.pair()  # the code on the screen has the new one
    assert certificate(folder).pin != before.pin


def other_key() -> bytes:
    return ec.generate_private_key(ec.SECP256R1()).private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )


async def test_a_link_that_does_not_start_says_so(
    make_app: MakeApp, pcs: Callable[[Harness], Pc], monkeypatch: pytest.MonkeyPatch
) -> None:
    pc = pcs(make_app())

    async def serve(self: object, sockets: list[socket.socket]) -> None:
        sockets[0].close()
        raise ssl.SSLError("no such cipher")

    monkeypatch.setattr(module._Server, "serve", serve)
    with pytest.raises(LinkError, match="did not start"):
        await pc.link.invite()
    assert not pc.link.listening


async def stranger(pc: Pc, says: bytes) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """Another device in the same Wi-Fi: another address, and no token."""
    anyone = ssl.create_default_context()
    anyone.check_hostname, anyone.verify_mode = False, ssl.CERT_NONE
    port = pc.h.app.settings.link.port
    line = await asyncio.open_connection("127.0.0.1", port, ssl=anyone, local_addr=("127.0.0.2", 0))
    line[1].write(says)
    return line


@pytest.mark.parametrize(
    "says",
    [b"", b"GET /hello HTTP/1.1\r\nHost: x\r\n", b"GET / HTTP/1.1\r\nHost: x\r\n\r\nGET / HT"],
    ids=["nothing", "half a request", "one and a half"],
)
async def test_nobody_keeps_your_phone_out(
    make_app: MakeApp, pcs: Callable[[Harness], Pc], monkeypatch: pytest.MonkeyPatch, says: bytes
) -> None:
    monkeypatch.setattr(module, "LINES", 9)
    monkeypatch.setattr(module, "LINES_EACH", 3)
    monkeypatch.setattr(module, "SILENT_S", 0.4)
    pc = pcs(make_app())
    await pc.pair()
    lines = [await stranger(pc, says) for _ in range(12)]
    assert (await pc.send("GET", "/hello")).status_code == 200
    gone = [asyncio.wait_for(reader.read(), 5) for reader, _ in lines]
    await asyncio.gather(*gone, return_exceptions=True)  # no TimeoutError: the PC hung up
    assert all(reader.at_eof() or reader.exception() for reader, _ in lines)
    assert (await pc.send("GET", "/hello")).status_code == 200
    for _, writer in lines:
        writer.transport.abort()


async def test_hanging_up_stops_the_pc(make_app: MakeApp, pcs: Callable[[Harness], Pc]) -> None:
    """There is one model, and the next question must not wait for an answer nobody hears."""
    pc = pcs(make_app([Hang(), reply("Paris.")]))
    await pc.pair()
    with pytest.raises(httpx.ReadTimeout):
        await pc.send("POST", "/ask", json={"text": "tell me a long story"}, timeout=0.5)
    answer = await pc.send("POST", "/ask", json={"text": "what is the capital of France"})
    assert answer.json() == {"say": "Paris."}


@pytest.mark.parametrize("messages", [5, "hi", {"role": "user"}, [5, {"role": ["user"]}], None])
def test_messages_that_are_none(messages: Any) -> None:
    assert only_words({"messages": messages})["messages"] == []
