"""The PC's end of the link (ADR-184): it listens while a phone is paired or being paired, and
answers for Jarvis.

What a phone asks goes to an agent of its own, with a conversation of its own. It has the tools
that find something out or need no yes, and none that take the PC's screen, mouse, or keyboard:
whoever holds the phone is not sitting in front of it.
"""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import logging
import socket
from collections.abc import Callable, Iterator, Sequence
from typing import Any

import httpx
import segno
import uvicorn
from uvicorn.protocols.http.h11_impl import H11Protocol

from jarvis.app import App
from jarvis.core.agent import Agent
from jarvis.core.channel import ConfirmationRequest
from jarvis.core.events import EventBus
from jarvis.core.executor import ToolExecutor
from jarvis.core.hands import NEEDS_HANDS
from jarvis.link.keys import Certificate, Invitation, Phone, Phones, certificate
from jarvis.link.server import Json, NoModel, create_link_server, only_words
from jarvis.storage.repositories import Preferences
from jarvis.tools.base import Risk
from jarvis.tools.policy import PolicyGate
from jarvis.tools.recall import relevant_memories
from jarvis.tools.registry import Registry

log = logging.getLogger(__name__)

TAILSCALE = ipaddress.ip_network("100.64.0.0/10")
# They talk to whoever sits at the PC.
ONLY_HERE = frozenset({"ask_user", "speak", "learn_my_voice", "start_notes", "stop_notes"})
ASKS = "That needs your yes at the PC, so I can't do it from the phone."
LINES, LINES_EACH = 64, 8  # connections at the same time: all, and from one address
SILENT_S = 10.0  # without a whole request


class LinkError(Exception):
    """In words for you."""


class AwayChannel:
    """Nobody is at the PC to say yes."""

    name = "phone"

    async def confirm(self, request: ConfirmationRequest) -> bool:
        return False

    async def ask(self, question: str, options: Sequence[str] | None = None) -> str:
        return ""


def for_phones(registry: Registry) -> Registry:
    """What may run for a question from a phone. In code, and not a matter of settings."""
    return Registry(
        tool
        for tool in registry
        if tool.risk is Risk.SAFE and tool.name not in NEEDS_HANDS | ONLY_HERE
    )


def reachable_at() -> list[str]:
    """This PC's addresses, the likeliest first: the one it uses itself, Tailscale's, its name."""
    found: list[str] = []
    with contextlib.suppress(OSError), socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.connect(("192.0.2.1", 9))  # only asks Windows for the way out; nothing is sent
        found.append(probe.getsockname()[0])
    with contextlib.suppress(OSError):
        own = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
        found += [str(one[4][0]) for one in own if ipaddress.ip_address(one[4][0]) in TAILSCALE]
    usable = [one for one in found if not ipaddress.ip_address(one).is_loopback]
    return [*dict.fromkeys(usable), f"{socket.gethostname().lower()}.local"]


def on_this_pc(address: str) -> bool:
    host = httpx.URL(address).host
    with contextlib.suppress(ValueError):
        return ipaddress.ip_address(host).is_loopback
    return host == "localhost"


def _address(line: Any) -> str:
    return str(line.client[0]) if line.client else ""


class _Line(H11Protocol):
    """One connection. Without this, any device in the same Wi-Fi could open all there are, say
    nothing or half a request on them, and your phone would be turned away for as long as it
    likes."""

    def connection_made(self, transport: asyncio.Transport) -> None:  # type: ignore[override]
        super().connection_made(transport)
        self._idle_since = self.loop.time()
        self._look = self.loop.call_later(SILENT_S, self._still_talking)
        same = [one for one in self.connections if _address(one) == _address(self)]
        if len(same) > LINES_EACH:
            transport.abort()

    def on_response_complete(self) -> None:
        super().on_response_complete()
        self._idle_since = self.loop.time()

    def _still_talking(self) -> None:
        rest = SILENT_S
        if self.cycle is None or self.cycle.response_complete:  # nothing is being answered
            rest = self._idle_since + SILENT_S - self.loop.time()
            if rest <= 0:
                self.transport.abort()
                return
        self._look = self.loop.call_later(rest, self._still_talking)

    def connection_lost(self, exc: Exception | None) -> None:
        self._look.cancel()
        super().connection_lost(exc)


class _Server(uvicorn.Server):
    """Ctrl+C belongs to Jarvis's own server, which ends this one too."""

    @contextlib.contextmanager
    def capture_signals(self) -> Iterator[None]:
        yield


class PhoneLink:
    def __init__(
        self,
        app: App,
        prefs: Preferences,
        *,
        changed: Callable[[], None] = lambda: None,
        linked: Callable[[str], None] = lambda _name: None,
        show: Callable[[], object] = lambda: None,
        http: httpx.AsyncClient | None = None,
        host: str = "0.0.0.0",
    ) -> None:
        self._app = app
        self._cfg = app.settings.link
        self._changed = changed
        self._linked = linked
        self._show = show
        self._host = host
        self._http = http or httpx.AsyncClient(timeout=180)
        self.phones = Phones(prefs)
        self.invitation: Invitation | None = None
        self._pem: Certificate | None = None
        self._agents: dict[str, Agent] = {}
        self._server: uvicorn.Server | None = None
        self._task: asyncio.Task[None] | None = None
        self._leaving: asyncio.Task[None] | None = None
        self._waiting: asyncio.Task[None] | None = None
        self._one_at_a_time = asyncio.Semaphore(1)  # the PC has one graphics card

    # Listening

    @property
    def listening(self) -> bool:
        return self._task is not None and not self._task.done()

    async def start(self) -> None:
        """At Jarvis's start: only when there is a phone that could come."""
        if self._cfg.enabled and self.phones.all():
            await self._listen()

    async def _listen(self) -> None:
        if self.listening:
            return
        self._pem = await asyncio.to_thread(certificate, self._app.settings.data_dir)
        door = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            door.bind((self._host, self._cfg.port))
        except OSError as exc:
            door.close()
            raise LinkError(f"Another program uses port {self._cfg.port}.") from exc
        config = uvicorn.Config(
            create_link_server(self),
            log_config=None,
            access_log=False,
            lifespan="off",
            ssl_certfile=str(self._pem.file),
            ssl_keyfile=str(self._pem.key),
            http=_Line,
            ws="none",
            limit_concurrency=LINES,
            timeout_keep_alive=10,
        )
        self._server = _Server(config)
        self._task = asyncio.create_task(self._server.serve(sockets=[door]), name="phone-link")
        while not self._server.started and not self._task.done():  # noqa: ASYNC110
            await asyncio.sleep(0.02)
        if self._task.done():
            log.error("The phone link did not start", exc_info=self._task.exception())
            raise LinkError("The phone link did not start. The log has more.")

    async def close(self) -> None:
        if self._waiting is not None:
            self._waiting.cancel()
        await self._hang_up()
        await self._http.aclose()

    async def _hang_up(self) -> None:
        if self._server is not None and self._task is not None:
            self._server.should_exit = True
            self._server.force_exit = True
            await asyncio.wait({self._task}, timeout=5)
        self._server = self._task = None

    # Pairing

    async def invite(self) -> None:
        """A new QR code. The one before is no longer good."""
        if not self._cfg.enabled:
            raise LinkError("The phone link is off in the settings ([link] enabled).")
        await self._listen()
        self.invitation = Invitation()
        if self._waiting is not None:
            self._waiting.cancel()
        self._waiting = asyncio.create_task(self._nobody_came(self.invitation), name="phone-code")
        self._changed()

    async def _nobody_came(self, invitation: Invitation) -> None:
        """A code nobody used closes the door again, unless a linked phone may still come."""
        await asyncio.sleep(invitation.seconds + 1)
        if self.invitation is invitation:
            self.invitation = None
            if not self.phones.all():
                await self._hang_up()
            self._changed()

    async def show(self) -> None:
        """The page with a fresh QR code."""
        await self.invite()
        await asyncio.to_thread(self._show)

    def state(self) -> Json:
        """For the page with the QR code."""
        seconds = self.invitation.seconds if self.invitation else 0
        shown: Json = {"seconds": seconds}
        if self.invitation is not None and self._pem is not None and seconds:
            hosts = reachable_at()
            link = self.invitation.link(socket.gethostname(), hosts, self._cfg.port, self._pem.pin)
            shown |= {"link": link, "hosts": hosts, "picture": picture(link)}
        seen = self.phones.seen
        phones = [
            {"id": one.id, "name": one.name, "since": one.since, "seen": seen.get(one.id)}
            for one in self.phones.all()
        ]
        return {"type": "phones", "code": shown, "phones": phones, "listening": self.listening}

    def accept(self, code: str, name: str) -> tuple[Phone, str] | None:
        if self.invitation is None or not self.invitation.accept(code):
            return None
        self.invitation = None
        phone, token = self.phones.add(name)
        self._changed()
        self._linked(phone.name)
        return phone, token

    async def remove(self, phone_id: str) -> bool:
        gone = self.phones.remove(phone_id)
        self._agents.pop(phone_id, None)
        if not self.phones.all() and self.invitation is None:
            await self._hang_up()
        self._changed()
        return gone

    def leave(self, phone: Phone) -> None:
        """The phone ends the link. It hears so first: with the last one the server goes too."""

        async def soon() -> None:
            await asyncio.sleep(0.2)
            await self.remove(phone.id)

        self._leaving = asyncio.create_task(soon(), name="phone-leaves")

    # What a phone may ask for

    def whose(self, token: str) -> Phone | None:
        return self.phones.whose(token)

    def about_me(self) -> Json:
        return {"pc": socket.gethostname(), "hosts": reachable_at(), "port": self._cfg.port}

    async def ask(self, phone: Phone, text: str) -> str:
        agent = self._agents.get(phone.id)
        if agent is None:
            agent = self._agents[phone.id] = self._agent()
        async with self._one_at_a_time:
            result = await agent.run_turn(text, source="phone")
        refused = any(one.decision == "denied" for one in result.outcomes)
        return ASKS if refused else result.text

    def _agent(self) -> Agent:
        app = self._app
        registry, bus = for_phones(app.registry), EventBus()
        executor = ToolExecutor(
            settings=app.settings,
            registry=registry,
            policy=PolicyGate(app.settings.safety),
            audit=app.audit,
            bus=bus,
        )
        return Agent(
            settings=app.settings,
            llm=app.llm,
            registry=registry,
            executor=executor,
            history=app.history,
            bus=bus,
            channel=AwayChannel(),
            services=app.services,
            router=app.router,
            second=True,
        )

    async def facts(self, task: str) -> list[str]:
        return await relevant_memories(self._app.services, task) if task.strip() else []

    async def complete(self, request: Json) -> Json:
        """Straight to the local model, never to a cloud one: this is your phone's screen."""
        provider = self._app.settings.llm.active()
        if not on_this_pc(provider.base_url):
            raise NoModel("The PC has no model of its own, and your screen stays out of a cloud.")
        wanted: Any = only_words(request) | {"model": provider.model}
        async with self._one_at_a_time:
            try:
                answer = await self._http.post(
                    f"{provider.base_url.rstrip('/')}/chat/completions", json=wanted
                )
                answer.raise_for_status()
                found: Json = answer.json()
            except (httpx.HTTPError, ValueError) as exc:
                log.warning("The model did not answer the phone: %s", exc)
                raise NoModel("The model on the PC does not answer. Is Ollama running?") from exc
        return found


def picture(link: str) -> str:
    """The QR code as an image address. Black on white in every theme, or no camera reads it."""
    return str(segno.make(link, error="m").svg_data_uri(scale=5, border=3, light="#fff"))
