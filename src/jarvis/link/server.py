"""What a paired phone may ask this PC for (ADR-184).

    POST /link                  the code from the screen, for a token of its own
    POST /unlink                this phone wants to go
    GET  /hello                 is the PC there, and where else can it be reached
    POST /ask                   a question for Jarvis, answered with your memory and your data
    POST /about                 what Jarvis knows about you that fits a task on the phone
    POST /v1/chat/completions   the local model, and only the local model

It is a server of its own, on a port of its own: the one for programs on this PC (server/app.py)
never listens to the network. Everything here runs inside TLS. Without a token, everything except
`/link` says the same "not allowed", and `/link` needs the code.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any, Protocol

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from jarvis import __version__
from jarvis.core.plain_text import whole_all
from jarvis.link.keys import Phone

log = logging.getLogger(__name__)

MAX_BODY = 256 * 1024
BODY_S = 20.0  # a stranger cannot keep a request open by sending it slowly
STILL_THERE_S = 0.5  # how often to look whether the phone still waits for its answer
MAX_WORDS = 2000  # characters of a question
MAX_TOKENS = 1000
Json = dict[str, Any]


class NoModel(Exception):
    """The local model did not answer. The message is safe to show."""


class Desk(Protocol):
    """The PC behind the server."""

    def accept(self, code: str, name: str) -> tuple[Phone, str] | None: ...

    def whose(self, token: str) -> Phone | None: ...

    def leave(self, phone: Phone) -> None: ...

    def about_me(self) -> Json: ...

    async def ask(self, phone: Phone, text: str) -> str: ...

    async def facts(self, task: str) -> list[str]: ...

    async def complete(self, request: Json) -> Json: ...


def _no(status: int = 403, why: str = "not allowed") -> JSONResponse:
    return JSONResponse({"error": why}, status_code=status)


async def _body(request: Request) -> Json | None:
    """At most 256 KB of JSON, whatever the phone says about its length."""
    data = b""
    try:
        async with asyncio.timeout(BODY_S):
            async for part in request.stream():
                data += part
                if len(data) > MAX_BODY:
                    return None
        found = whole_all(json.loads(data))
    except (TimeoutError, ValueError, RecursionError):
        return None
    return found if isinstance(found, dict) else None


class _NoBrowsers:
    """Not with `@app.middleware`: that one hides from a request that the phone hung up."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def unstored(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["Cache-Control"] = "no-store"
            await send(message)

        from_a_page = scope["type"] == "http" and "origin" in Headers(scope=scope)
        await (_no() if from_a_page else self._app)(scope, receive, unstored)


def create_link_server(desk: Desk) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)
    app.add_middleware(_NoBrowsers)

    def phone_of(request: Request) -> Phone | None:
        token = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
        return desk.whose(token) if token else None

    async def for_phone(
        request: Request, work: Callable[[Phone, Json], Awaitable[Json]]
    ) -> JSONResponse:
        phone = phone_of(request)
        if phone is None:
            return _no()
        body = await _body(request)
        if body is None:
            return _no(400, "that was not understood")
        doing = asyncio.ensure_future(work(phone, body))
        try:
            while not doing.done():
                await asyncio.wait({doing}, timeout=STILL_THERE_S)
                # You pressed Stop on the phone, or asked for something else. There is one graphics
                # card, and the next question must not wait for an answer that nobody hears.
                if not doing.done() and await request.is_disconnected():
                    log.info("The phone hung up before the answer")
                    return _no(499, "the phone hung up")
            return JSONResponse(doing.result())
        except NoModel as exc:
            return _no(503, str(exc))
        finally:
            doing.cancel()

    @app.post("/link")
    async def link(request: Request) -> JSONResponse:
        body = await _body(request) or {}
        added = desk.accept(str(body.get("code") or ""), str(body.get("name") or ""))
        if added is None:
            log.warning("A phone came with a code that is not good")
            return _no()
        phone, token = added
        log.info("Linked a phone: %s", phone.name)
        return JSONResponse({"token": token, **desk.about_me()})

    @app.post("/unlink")
    async def unlink(request: Request) -> JSONResponse:
        async def work(phone: Phone, _body: Json) -> Json:
            desk.leave(phone)
            return {}

        return await for_phone(request, work)

    @app.get("/hello")
    async def hello(request: Request) -> JSONResponse:
        if phone_of(request) is None:
            return _no()
        return JSONResponse({"version": __version__, **desk.about_me()})

    @app.post("/ask")
    async def ask(request: Request) -> JSONResponse:
        async def work(phone: Phone, body: Json) -> Json:
            text = " ".join(str(body.get("text") or "").split())[:MAX_WORDS]
            return {"say": await desk.ask(phone, text) if text else ""}

        return await for_phone(request, work)

    @app.post("/about")
    async def about(request: Request) -> JSONResponse:
        async def work(_phone: Phone, body: Json) -> Json:
            return {"facts": await desk.facts(str(body.get("task") or "")[:MAX_WORDS])}

        return await for_phone(request, work)

    @app.post("/v1/chat/completions")
    async def complete(request: Request) -> JSONResponse:
        async def work(_phone: Phone, body: Json) -> Json:
            return await desk.complete(body)

        return await for_phone(request, work)

    return app


def only_words(body: Json) -> Json:
    """From what the phone sent, the part that is for the model: text messages and two numbers.
    The model's name, tools, and anything else are this PC's to decide."""
    sent = body.get("messages")
    messages = [
        {"role": one["role"], "content": str(one.get("content") or "")}
        for one in (sent if isinstance(sent, list) else [])
        if isinstance(one, dict) and one.get("role") in ("system", "user", "assistant")
    ]
    wanted, warmth = body.get("max_tokens"), body.get("temperature")
    return {
        "messages": messages,
        # Ollama takes a number below zero as "never stop".
        "max_tokens": wanted if isinstance(wanted, int) and 0 < wanted < MAX_TOKENS else MAX_TOKENS,
        "temperature": warmth if isinstance(warmth, int | float) else 0.1,
        "stream": False,
    }
