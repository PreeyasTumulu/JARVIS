"""What one `jarvis serve` process shares: the app, the browser hub, and (optionally) voice.

Browser tabs, voice, and reminders all talk to the same agent, so a command typed in the page and
one spoken aloud land in the same conversation, and every tab sees both.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from jarvis import __version__
from jarvis.app import App
from jarvis.core.agent import TurnStatus
from jarvis.server.hub import Client, Message, WebHub
from jarvis.tools.messaging.contacts import ContactError

if TYPE_CHECKING:
    from jarvis.bridge.service import BridgeService
    from jarvis.first_start import FirstStart
    from jarvis.voice.session import VoiceSession

log = logging.getLogger(__name__)

MAX_COMMAND_CHARS = 2000
HISTORY_TURNS = 20
AUDIT_ROWS = 50
MAX_NAME_CHARS = 80
MAX_ALIASES = 10
MAX_VCARD_CHARS = 2_000_000


class Runtime:
    def __init__(self, app: App, hub: WebHub, voice: VoiceSession | None = None) -> None:
        self.app = app
        self.hub = hub
        self.voice = voice
        self.bridge: BridgeService | None = None
        self.first: FirstStart | None = None  # until an installed Jarvis has its models
        self.leave: Callable[[], None] | None = None  # as "Quit Jarvis" in the tray
        self._web_turns: set[asyncio.Task[Any]] = set()
        app.bus.subscribe(hub.on_event)

    @property
    def busy(self) -> bool:
        return self.app.agent.busy

    def hello(self) -> Message:
        """Everything a tab needs when it connects: who we are, recent turns, open questions."""
        settings = self.app.settings
        history = [
            {
                "ts": row["ts"],
                "source": row["source"],
                "text": row["input_text"],
                "reply": row["response_text"],
                "status": row["status"],
            }
            for row in self.app.history.recent(HISTORY_TURNS)
        ]
        return {
            "type": "hello",
            "version": __version__,
            "model": self.app.llm.model,
            "busy": self.busy,
            "tasks": [lane.name for lane in self.app.agent.tasks],
            "voice": {
                "enabled": self.voice is not None,
                "wake_word": bool(self.voice and self.voice.wake_enabled),
                "hands_free": bool(self.voice and self.voice.hands_free),
                "state": self.voice.state if self.voice else "off",
                "ptt_hotkey": settings.voice.ptt_hotkey,
                "stop_hotkey": settings.voice.stop_hotkey,
            },
            "history": history,
            "open": self.hub.open_items(),
        }

    async def handle(self, client: Client, message: Message) -> None:
        """One request from a tab. Anything unexpected gets an error message, never a crash."""
        kind = message.get("type")
        if kind == "command":
            self._command(client, str(message.get("text") or ""))
        elif kind == "stop":
            await self.stop()
        elif kind == "confirm":
            # Only an explicit true approves; anything else is a no.
            self.hub.resolve(str(message.get("request_id")), message.get("approved") is True)
        elif kind == "answer":
            self.hub.answer(str(message.get("question_id")), str(message.get("text") or ""))
        elif kind == "mic":
            self._mic(client, message.get("on") is True)
        elif kind == "audit":
            client.send({"type": "audit", "rows": self.app.audit.recent(AUDIT_ROWS)})
        elif kind == "contacts":
            client.send(self.contacts_message())
        elif kind in ("contact_add", "contact_remove", "contact_import"):
            self._change_contacts(client, kind, message)
        elif kind == "apps":
            client.send(await self.apps_message())
        elif kind in ("app_allow", "apps_allow_all"):
            await self._change_apps(client, kind, message)
        elif kind in ("phones", "phone_code", "phone_remove"):
            await self._phones(client, kind, str(message.get("id") or ""))
        elif kind == "setup" and self.first is not None:
            self._setup(client, self.first, message.get("start"))
        else:
            client.send({"type": "error", "message": f"Unknown request type {kind!r}."})

    async def _phones(self, client: Client, kind: str, phone_id: str) -> None:
        """The page with the QR code (ADR-184). A press on it is your yes."""
        from jarvis.link.service import LinkError

        link = self.app.services.link
        if link is None:
            client.send({"type": "error", "message": "The phone link is not running."})
            return
        try:
            if kind == "phone_code":
                await link.invite()
            elif kind == "phone_remove":
                await link.remove(phone_id)
        except LinkError as exc:
            client.send({"type": "error", "message": str(exc)})
        client.send(link.state())

    def _setup(self, client: Client, first: FirstStart, start: object) -> None:
        """The page of the first start: how far it is, and your yes (ADR-182)."""
        from jarvis.first_start import SetupError

        if start is not None:
            try:
                first.begin(str(start))
            except SetupError as exc:
                client.send({"type": "setup_error", "message": str(exc)})
                return
        client.send(first.state())

    def _command(self, client: Client, raw: str) -> None:
        text = raw.strip()
        if not text:
            return
        if len(text) > MAX_COMMAND_CHARS:
            client.send({"type": "error", "message": "That command is too long."})
            return
        turn = asyncio.create_task(self._typed_turn(text), name="web-turn")
        self._web_turns.add(turn)
        turn.add_done_callback(self._web_turns.discard)

    async def _typed_turn(self, text: str) -> None:
        """A command typed on the page. "No, the other file" changes the one that runs (ADR-149),
        and otherwise a longer one goes on in the background (ADR-176). With server.speak_replies
        the answer is said too."""
        await self.app.agent.make_room(text)
        result = await self.app.agent.run_turn(text, source="web")
        if not (self.app.settings.server.speak_replies and result.text):
            return
        if result.status is TurnStatus.CANCELLED:
            return
        try:
            said = f'About "{result.about}": {result.text}' if result.about else result.text
            if self.voice is not None:
                await self.voice.announce(said)
            else:
                await self.app.services.tts.speak(said)
        except Exception:
            log.warning("Could not speak the reply", exc_info=True)

    def contacts_message(self, note: str = "", error: bool = False, added: bool = False) -> Message:
        book = self.app.services.contacts
        return {
            "type": "contacts",
            "contacts": [contact.as_dict() for contact in book.all()],
            "note": note,
            "error": error,
            "added": added,
        }

    def _change_contacts(self, client: Client, kind: str, message: Message) -> None:
        """Contacts are yours to edit from the page; the model has no tool that changes them."""
        book = self.app.services.contacts
        try:
            if kind == "contact_add":
                aliases = message.get("aliases") or []
                if not isinstance(aliases, list) or len(aliases) > MAX_ALIASES:
                    raise ContactError(f"Give at most {MAX_ALIASES} other names.")
                contact = book.add(
                    str(message.get("name") or "")[:MAX_NAME_CHARS],
                    str(message.get("phone") or "")[:MAX_NAME_CHARS],
                    [str(alias)[:MAX_NAME_CHARS] for alias in aliases],
                )
                note = f"Added {contact.name}."
            elif kind == "contact_remove":
                note = f"Removed {book.remove(str(message.get('id') or '')).name}."
            else:
                text = str(message.get("text") or "")
                if len(text) > MAX_VCARD_CHARS:
                    raise ContactError("That file is too large.")
                result = book.import_vcard(text)
                note = f"Imported {len(result.added)} contacts."
                if result.skipped:
                    note += f" Skipped {len(result.skipped)}: " + "; ".join(result.skipped[:5])
        except ContactError as exc:
            client.send(self.contacts_message(str(exc), error=True))
            return
        self.hub.broadcast(self.contacts_message(note, added=kind == "contact_add"))

    async def apps_message(self, note: str = "", error: bool = False) -> Message:
        allowed = self.app.services.allowed
        assert allowed is not None  # set by build_app
        return {"type": "apps", "apps": await allowed.listing(), "note": note, "error": error}

    async def _change_apps(self, client: Client, kind: str, message: Message) -> None:
        """Which apps need no yes (ADR-137). The model has no tool that changes this."""
        allowed = self.app.services.allowed
        assert allowed is not None
        what = message.get("what")
        try:
            if kind == "apps_allow_all":
                note = f"All {await allowed.open_all()} apps open without asking."
            elif what == "open" or what == "control":
                on = message.get("on") is True
                name = await allowed.switch(str(message.get("name") or ""), what, on)
                does = "opens" if what == "open" else "takes clicks and typing"
                note = f"{name} {does} without asking." if on else f"{name} asks first."
            else:
                raise ValueError("That is not something to allow.")
        except ValueError as exc:
            client.send(await self.apps_message(str(exc), error=True))
            return
        self.hub.broadcast(await self.apps_message(note))

    def _mic(self, client: Client, on: bool) -> None:
        """The page's talk button works like holding the push-to-talk hotkey."""
        if self.voice is None:
            client.send({"type": "error", "message": "Voice is off in this session."})
            return
        if self.voice.muted:
            client.send(
                {"type": "error", "message": "The microphone is off. Turn it on from the tray."}
            )
            return
        self.voice.on_hotkey("ptt", "down" if on else "up")

    async def undo(self, turn_id: str) -> None:
        """The notch's Undo button (ADR-165). A press gets its answer in the notch, not aloud."""
        if not self.busy:
            await self.app.services.tts.stop()  # it may still be saying what it did
            await self.app.agent.undo_turn(turn_id)

    async def stop(self) -> None:
        """The Stop button: cancel the command, speech, listening, and open questions."""
        if self.voice is not None:
            await self.voice.stop()
        else:
            self.app.agent.stop()
            await self.app.services.tts.stop()
