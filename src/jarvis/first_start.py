"""The first start of an installed Jarvis: what this PC needs, fetched once, after one yes
(ADR-182).

The order is the point. Speech comes first, and then Jarvis already answers, opens things, and
sets timers, because none of that needs a language model. The model is the big one and follows.
Whatever is there already is left alone, and whatever was cut off goes on where it stopped: after
a lost connection, and after a restart of the PC.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import subprocess
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import httpx

from jarvis.config import PACKAGES, REPO_ROOT, ProviderSettings, Settings, save_model
from jarvis.llm.model_file import recipe
from jarvis.platform.machine import Machine
from jarvis.platform.signature import signed_by
from jarvis.storage.repositories import Preferences
from jarvis.voice.models import SPEECH_BYTES, ensure_speech, speech_ready

log = logging.getLogger(__name__)

CHOICE = "first_start.model"  # the yes, and to what: it goes on by itself after a restart
OVER = "first_start.over"  # the steps that are done, or that were given up
OLLAMA_SETUP = "https://ollama.com/download/OllamaSetup.exe"
OLLAMA_SIGNER = "Ollama Inc."
OLLAMA_BYTES = 2_110_000_000
GRAPHICS_BYTES = 1_373_000_000
MEANING = "nomic-embed-text"
MEANING_BYTES = 274_000_000
ROOM_GB = 4.0  # has to stay free when everything is there
LOOK_S = 0.5
TRIES = 5
RETRY_S = (3.0, 10.0, 30.0, 60.0)
STARTS_S = 60.0


@dataclass(frozen=True)
class Model:
    id: str
    name: str
    about: str
    source: str  # its name at Ollama
    alias: str  # Jarvis's own name for it, with room for its tools
    bytes: int


# Both measured on the same 97 commands: 89 and 88 percent right (docs/benchmarks/phase24.md).
LARGE = Model(
    "large",
    "Hermes 3, 8B",
    "The one Jarvis is built with. Makes up the least.",
    "hermes3:8b",
    "jarvis-hermes3",
    4_661_000_000,
)
SMALL = Model(
    "small",
    "Llama 3.2, 3B",
    "Answers about three times faster and needs less memory. Errs a little more often.",
    "llama3.2:3b",
    "jarvis-llama3.2",
    2_020_000_000,
)
NONE = Model(
    "none",
    "No language model",
    "Commands like opening apps, timers, music, and typing work. Questions do not.",
    "",
    "",
    0,
)
MODELS = {model.id: model for model in (LARGE, SMALL, NONE)}


def fits(pc: Machine) -> list[Model]:
    """What this PC can run, the best one for it first."""
    large = pc.card_gb >= 5.5 or (pc.card_gb >= 3.5 and pc.memory_gb >= 14)
    possible = [SMALL] if pc.memory_gb >= 7 else []
    if large:
        possible.insert(0, LARGE)
    elif pc.memory_gb >= 14:  # it works, and every answer takes its time
        possible.append(LARGE)
    return [*possible, NONE]


@dataclass
class Step:
    id: str
    title: str
    bytes: int
    state: str = "waiting"  # running, done, failed
    done: int = 0
    note: str = ""


class SetupError(Exception):
    """Said on the page, in plain words."""


@dataclass
class Ollama:
    """The program that runs the language model."""

    base_url: str
    folder: Path = field(
        default_factory=lambda: Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama"
    )

    @property
    def app(self) -> Path:
        return self.folder / "ollama app.exe"

    def start(self) -> None:
        subprocess.Popen([str(self.app), "hidden"], close_fds=True)

    async def names(self, http: httpx.AsyncClient) -> set[str] | None:
        """The models it has, or None when it does not answer."""
        try:
            answer = await http.get(f"{self.base_url}/api/tags", timeout=3)
            answer.raise_for_status()
            return {str(one["name"]).removesuffix(":latest") for one in answer.json()["models"]}
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return None

    async def wake(self, http: httpx.AsyncClient) -> set[str] | None:
        """Its models. It is started first when it is installed and does not run."""
        names = await self.names(http)
        if names is None and self.app.exists():
            await asyncio.to_thread(self.start)
        deadline = time.monotonic() + STARTS_S
        while names is None and time.monotonic() < deadline:
            await asyncio.sleep(1)
            names = await self.names(http)
        return names


class FirstStart:
    def __init__(
        self,
        settings: Settings,
        prefs: Preferences,
        pc: Machine,
        changed: Callable[[dict[str, Any]], None],
        *,
        http: httpx.AsyncClient | None = None,
        ollama: Ollama | None = None,
        model_ready: Callable[[], None] = lambda: None,
        talk: Callable[[], str] = lambda: "Just say",
    ) -> None:
        self._settings = settings
        self._prefs = prefs
        self._pc = pc
        self._changed = changed
        self._http = http or httpx.AsyncClient(follow_redirects=True, timeout=60)
        self._provider: ProviderSettings = settings.llm.active()
        self.ollama = ollama or Ollama(self._provider.base_url.removesuffix("/v1").rstrip("/"))
        self._model_ready = model_ready
        self._talk = talk  # "Say Hey Jarvis, then", as it is set up here
        self._steps: list[Step] = []
        self._task: asyncio.Task[None] | None = None
        self._told = 0.0
        self.speech = asyncio.Event()  # set when Jarvis can hear and speak
        if speech_ready(settings):
            self.speech.set()

    # What the page shows

    @property
    def needed(self) -> bool:
        """Whether the page comes instead of the chat: nobody has said yes, or it is not done."""
        missing = [one for one in self._steps if one.state != "done" and one.id != "graphics"]
        return self._prefs.get(CHOICE) is None or bool(missing)

    def state(self) -> dict[str, Any]:
        options = fits(self._pc)
        return {
            "type": "setup",
            "needed": self.needed,
            "running": self._task is not None and not self._task.done(),
            "speech": self.speech.is_set(),
            "talk": self._talk(),
            "pc": {
                "memory_gb": round(self._pc.memory_gb),
                "card": self._pc.card,
                "card_gb": round(self._pc.card_gb),
                "free_gb": round(self._pc.free_gb),
            },
            "models": [
                {"id": one.id, "name": one.name, "about": one.about, "bytes": self._size(one)}
                for one in options
            ],
            "chosen": self._prefs.get(CHOICE) or options[0].id,
            "steps": [asdict(one) for one in self._steps],
        }

    def _size(self, model: Model) -> int:
        return sum(one.bytes for one in self._plan(model))

    def excuse(self) -> str:
        """What Jarvis says instead of "I can't reach the model"."""
        for one in self._steps:
            if one.id in ("ollama", "model") and one.state == "failed":
                return "My language model did not arrive. Open Jarvis to try again."
            if one.id == "model" and one.state != "done":
                return (
                    "My language model is still on its way, so I can't answer questions yet. "
                    "Opening apps, timers, and music work already."
                )
        if self._prefs.get(CHOICE) == NONE.id:
            return "I have no language model here, so I can't answer questions like that."
        return ""

    # The work

    def _plan(self, model: Model) -> list[Step]:
        steps = [Step("speech", "Hearing and speaking", SPEECH_BYTES)]
        if model.source:
            if not self.ollama.app.exists():
                steps.append(Step("ollama", "Ollama, which runs the model", OLLAMA_BYTES))
            steps.append(Step("model", model.name, model.bytes + MEANING_BYTES))
        if self._pc.nvidia and self._pc.card_gb >= 3.5 and PACKAGES.exists():
            steps.append(Step("graphics", "Hearing on your graphics card", GRAPHICS_BYTES))
        return steps

    def begin(self, choice: str) -> None:
        """Your yes on the page, or "again"."""
        if self._task is not None and not self._task.done():
            return
        if choice == "again":
            choice = str(self._prefs.get(CHOICE))
        model = MODELS.get(choice)
        if model not in fits(self._pc):
            raise SetupError("This PC cannot run that one.")
        assert model is not None
        need = self._size(model) / 1e9 + ROOM_GB
        if self._prefs.get(CHOICE) is None and need > self._pc.free_gb:
            raise SetupError(
                f"This needs {need:.0f} GB of free space, and {self._pc.free_gb:.0f} GB are free."
            )
        self._prefs.set(CHOICE, model.id)
        self._prefs.set(OVER, [])
        self._start(model)

    def _start(self, model: Model) -> None:
        self._steps = self._plan(model)
        self._task = asyncio.create_task(self._run(model), name="first-start")

    def go_on(self) -> None:
        """At every start: what a restart cut off goes on by itself."""
        model = MODELS.get(self._prefs.get(CHOICE) or "")
        over = self._prefs.get(OVER, [])
        if model is not None and any(step.id not in over for step in self._plan(model)):
            self._start(model)

    async def close(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        await self._http.aclose()

    async def _run(self, model: Model) -> None:
        work: dict[str, Callable[[Step], Awaitable[None]]] = {
            "speech": self._get_speech,
            "ollama": self._get_ollama,
            "model": lambda step: self._get_model(step, model),
            "graphics": self._get_graphics,
        }
        for step in self._steps:
            if step.id in self._prefs.get(OVER, []):
                step.state, step.done = "done", step.bytes
                continue
            step.state = "running"
            self._tell(now=True)
            try:
                await self._patiently(work[step.id], step)
                step.state, step.done = "done", step.bytes
            except Exception as exc:
                log.warning("First start: %s failed", step.id, exc_info=True)
                known = isinstance(exc, SetupError)
                step.state = "failed"
                step.note = str(exc) if known else "The download did not work. Is the PC online?"
                if step.id == "ollama":
                    break  # nothing can run the model
            if step.state == "done" or step.id == "graphics":  # that one is only for speed
                self._prefs.set(OVER, [*self._prefs.get(OVER, []), step.id])
            self._tell(now=True)
        self._task = None
        self._tell(now=True)

    async def _patiently(self, work: Callable[[Step], Awaitable[None]], step: Step) -> None:
        """Connections break. Each of these goes on where it stopped."""
        for attempt in range(TRIES):
            try:
                await work(step)
                return
            except (httpx.HTTPError, OSError) as exc:
                if attempt == TRIES - 1:
                    raise
                log.info("First start: %s stopped (%s), again soon", step.id, exc)
                step.note = "The connection broke. Trying again."
                self._tell(now=True)
                await asyncio.sleep(RETRY_S[min(attempt, len(RETRY_S) - 1)])
                step.note = ""

    def _tell(self, *, now: bool = False) -> None:
        if now or time.monotonic() - self._told >= LOOK_S:
            self._told = time.monotonic()
            self._changed(self.state())

    async def _get_speech(self, step: Step) -> None:
        loading = asyncio.create_task(asyncio.to_thread(ensure_speech, self._settings))
        while not loading.done():
            await asyncio.wait({loading}, timeout=LOOK_S)
            there = await asyncio.to_thread(_size_of, self._settings.models_dir)
            step.done = min(there, step.bytes)
            self._tell()
        await loading
        self.speech.set()

    async def _get_ollama(self, step: Step) -> None:
        if await self.ollama.names(self._http) is not None:
            return
        file = self._settings.data_dir / "OllamaSetup.exe"
        await fetch(self._http, OLLAMA_SETUP, file, self._progress(step))
        step.note = "Installing"
        self._tell(now=True)
        if not await asyncio.to_thread(signed_by, file, OLLAMA_SIGNER):
            file.unlink(missing_ok=True)
            raise SetupError("The Ollama installer is not signed by Ollama, so I threw it away.")
        code = await asyncio.to_thread(_run_hidden, [str(file), "/VERYSILENT", "/NORESTART"])
        if code:
            raise SetupError(f"Ollama could not be installed (code {code}).")
        file.unlink(missing_ok=True)
        step.note = ""

    async def _get_model(self, step: Step, model: Model) -> None:
        names = await self._wake_ollama()
        before = 0
        for name, size in ((model.source, model.bytes), (MEANING, MEANING_BYTES)):
            if name not in names:
                async for done in self._pull(name):
                    step.done = min(before + done, step.bytes)
                    self._tell()
            before += size
            step.done = before
        if model.alias not in names:
            await self._create(model)
        self._provider.model = model.alias
        save_model(self._settings.llm.default, model.alias)
        self._model_ready()

    async def _wake_ollama(self) -> set[str]:
        names = await self.ollama.wake(self._http)
        if names is None:
            raise SetupError("Ollama does not answer. Start it from the Start menu and try again.")
        return names

    async def _pull(self, name: str) -> AsyncIterator[int]:
        """Bytes so far. Ollama keeps what it has when this is cut off."""
        parts: dict[str, int] = {}
        url = f"{self.ollama.base_url}/api/pull"
        async with self._http.stream("POST", url, json={"model": name}, timeout=300) as answer:
            answer.raise_for_status()
            async for line in answer.aiter_lines():
                told = json.loads(line) if line.strip() else {}
                if "error" in told:
                    raise httpx.TransportError(str(told["error"]))
                if "digest" in told:
                    parts[told["digest"]] = int(told.get("completed") or 0)
                    yield sum(parts.values())
                if told.get("status") == "success":
                    return
        raise httpx.TransportError("the download ended early")

    async def _create(self, model: Model) -> None:
        made = recipe(model.alias)
        answer = await self._http.post(f"{self.ollama.base_url}/api/create", json=made, timeout=300)
        answer.raise_for_status()

    async def _get_graphics(self, step: Step) -> None:
        """Two libraries that let the speech model use an NVIDIA card. Used from the next start."""
        folder = REPO_ROOT / ".venv" / "Lib" / "site-packages" / "nvidia"
        work = asyncio.create_task(
            asyncio.to_thread(_run_hidden, ["cmd.exe", "/c", str(PACKAGES), "graphics"])
        )
        while not work.done():
            await asyncio.wait({work}, timeout=LOOK_S * 4)
            there = await asyncio.to_thread(_size_of, folder)
            step.done = min(there // 2, step.bytes)  # it is packed for the download
            self._tell()
        if await work:
            raise SetupError("It did not work. Jarvis hears you without it, a little slower.")
        step.note = "From the next start on"

    def _progress(self, step: Step) -> Callable[[int], None]:
        def told(done: int) -> None:
            step.done = min(done, step.bytes)
            self._tell()

        return told


async def fetch(
    http: httpx.AsyncClient, url: str, file: Path, progress: Callable[[int], None]
) -> None:
    """A big file, going on where it stopped."""
    part = file.with_suffix(".part")
    part.parent.mkdir(parents=True, exist_ok=True)
    have = part.stat().st_size if part.exists() else 0
    headers = {"Range": f"bytes={have}-"} if have else {}
    async with http.stream("GET", url, headers=headers) as answer:
        if answer.status_code == httpx.codes.REQUESTED_RANGE_NOT_SATISFIABLE:
            part.unlink()  # something else lies there now
            raise httpx.TransportError("the file has changed")
        answer.raise_for_status()
        more = answer.status_code == httpx.codes.PARTIAL_CONTENT
        have = have if more else 0
        with part.open("ab" if more else "wb") as out:
            async for piece in answer.aiter_bytes(1 << 20):
                out.write(piece)
                have += len(piece)
                progress(have)
    part.replace(file)


def _size_of(folder: Path) -> int:
    total = 0
    for root, _, names in os.walk(folder):
        for name in names:
            with contextlib.suppress(OSError):  # it was just renamed
                total += (Path(root) / name).lstat().st_size  # a link is not a second copy
    return total


def _run_hidden(command: list[str]) -> int:
    hidden = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.run(command, creationflags=hidden, check=False).returncode
