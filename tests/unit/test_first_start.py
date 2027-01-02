"""The first start of an installed Jarvis (ADR-182). No download here is real."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from jarvis import config, first_start
from jarvis.config import Settings, load_settings
from jarvis.core.channel import FirstAnswerChannel
from jarvis.first_start import (
    CHOICE,
    LARGE,
    MEANING,
    NONE,
    OLLAMA_SETUP,
    SMALL,
    FirstStart,
    Ollama,
    SetupError,
    fetch,
    fits,
)
from jarvis.platform import startup
from jarvis.platform.machine import Machine
from jarvis.platform.signature import _organisation
from jarvis.server.app import create_server
from jarvis.server.hub import WebChannel, WebHub
from jarvis.server.runtime import Runtime
from jarvis.storage.db import Database
from jarvis.storage.repositories import Preferences
from jarvis.voice.models import speech_ready
from tests.conftest import MakeApp

LAPTOP = Machine(15.3, "NVIDIA GeForce RTX 3050 Laptop GPU", 4.0, 300)
OFFICE = Machine(15.8, "Intel(R) UHD Graphics", 1.0, 300)
SMALL_PC = Machine(7.8, "", 0.0, 300)
TINY = Machine(3.9, "", 0.0, 300)


class Internet:
    """Ollama's website and the Ollama on this PC, as far as they are needed here."""

    def __init__(self, app: Path, *, running: bool = False, models: set[str] | None = None) -> None:
        self.app = app
        self.running = running
        self.models = models or set()
        self.asked: list[str] = []
        self.cut_off = 0  # this many downloads end in the middle

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.asked.append(path)
        if str(request.url) == OLLAMA_SETUP:
            return httpx.Response(200, content=b"installer")
        if not self.running:
            raise httpx.ConnectError("nobody there")
        if path == "/api/tags":
            return httpx.Response(
                200, json={"models": [{"name": f"{m}:latest"} for m in self.models]}
            )
        body = json.loads(request.content)
        if path == "/api/create":
            assert body["from"] in self.models
            assert body["parameters"]["num_ctx"] == 8192
            self.models.add(body["model"])
            return httpx.Response(200, json={"status": "success"})
        assert path == "/api/pull"
        lines: list[dict[str, Any]] = [{"status": "pulling", "digest": "a", "completed": 10}]
        if self.cut_off:
            self.cut_off -= 1
        else:
            self.models.add(body["model"])
            lines += [{"status": "pulling", "digest": "b", "completed": 5}, {"status": "success"}]
        return httpx.Response(200, text="\n".join(json.dumps(line) for line in lines))


class PC:
    def __init__(self, tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.tmp = tmp
        self.config = tmp / "config"
        self.config.mkdir()
        (self.config / "jarvis.toml").write_bytes(
            (config.REPO_ROOT / "config/jarvis.toml").read_bytes()
        )
        monkeypatch.setenv("JARVIS_CONFIG_DIR", str(self.config))
        self.settings: Settings = load_settings(overrides={"data_dir": str(tmp / "data")})
        self.prefs = Preferences(Database(tmp / "data" / "jarvis.db"))
        self.ollama = Ollama("http://127.0.0.1:11434", tmp / "Ollama")
        self.net = Internet(self.ollama.app)
        self.told: list[dict[str, Any]] = []
        self.ran: list[list[str]] = []
        self.speech = 0
        self.signed = True
        self.ready = 0
        monkeypatch.setattr(first_start, "ensure_speech", self._speech)
        monkeypatch.setattr(first_start, "signed_by", lambda _file, _who: self.signed)
        monkeypatch.setattr(first_start, "_run_hidden", self._run)
        monkeypatch.setattr(first_start, "RETRY_S", (0.0,))
        monkeypatch.setattr(first_start, "LOOK_S", 0.01)
        monkeypatch.setattr(Ollama, "start", lambda _self: setattr(self.net, "running", True))

    def _speech(self, _settings: Settings) -> None:
        self.speech += 1

    def _run(self, command: list[str]) -> int:
        self.ran.append(command)
        if command[0].endswith("OllamaSetup.exe"):
            assert Path(command[0]).read_bytes() == b"installer"
            self.ollama.app.parent.mkdir(exist_ok=True)
            self.ollama.app.touch()
        return 0

    def first(
        self, machine: Machine = OFFICE, changed: Callable[[dict[str, Any]], None] | None = None
    ) -> FirstStart:
        return FirstStart(
            self.settings,
            self.prefs,
            machine,
            changed or self.told.append,
            http=httpx.AsyncClient(transport=httpx.MockTransport(self.net)),
            ollama=self.ollama,
            model_ready=lambda: setattr(self, "ready", self.ready + 1),
        )


@pytest.fixture
def pc(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> PC:
    return PC(tmp_path, monkeypatch)


async def over(first: FirstStart) -> dict[str, Any]:
    async with asyncio.timeout(10):
        if first._task is not None:
            await first._task
    return first.state()


def states(state: dict[str, Any]) -> dict[str, str]:
    return {step["id"]: step["state"] for step in state["steps"]}


def test_what_fits_which_pc() -> None:
    assert fits(LAPTOP) == [LARGE, SMALL, NONE]
    assert fits(OFFICE) == [SMALL, LARGE, NONE]  # the large one works, slowly
    assert fits(SMALL_PC) == [SMALL, NONE]
    assert fits(TINY) == [NONE]
    assert fits(Machine(7.8, "NVIDIA GeForce RTX 4060", 8.0, 300))[0] is LARGE


async def test_nothing_is_fetched_before_the_yes(pc: PC) -> None:
    first = pc.first()
    first.go_on()
    state = first.state()
    assert state["needed"]
    assert not state["running"]
    assert not state["steps"]
    assert [one["id"] for one in state["models"]] == ["small", "large", "none"]
    assert state["models"][0]["bytes"] > SMALL.bytes  # everything that comes with it
    assert not pc.net.asked


async def test_speech_first_then_ollama_then_the_model(pc: PC) -> None:
    first = pc.first()
    first.begin("small")
    state = await over(first)
    assert states(state) == {"speech": "done", "ollama": "done", "model": "done"}
    assert first.speech.is_set()
    assert not state["needed"]
    assert {SMALL.source, SMALL.alias, MEANING} <= pc.net.models
    assert pc.ran[0][1:] == ["/VERYSILENT", "/NORESTART"]
    assert not (pc.settings.data_dir / "OllamaSetup.exe").exists()
    assert pc.ready == 1
    running = [next((s["id"] for s in t["steps"] if s["state"] == "running"), "") for t in pc.told]
    assert [one for at, one in enumerate(running) if one and one not in running[:at]] == [
        "speech",
        "ollama",
        "model",
    ]


async def test_the_choice_stays_and_your_own_settings_win(pc: PC) -> None:
    first = pc.first()
    first.begin("small")
    await over(first)
    assert pc.settings.llm.active().model == SMALL.alias  # from now on
    assert load_settings().llm.active().model == SMALL.alias  # and at the next start
    (pc.config / "local.toml").write_text('[llm.providers.local]\nmodel = "mine"\n', "utf-8")
    assert load_settings().llm.active().model == "mine"


async def test_an_ollama_that_is_there_is_left_alone(pc: PC) -> None:
    pc.ollama.app.parent.mkdir()
    pc.ollama.app.touch()
    pc.net.models = {LARGE.source, LARGE.alias, MEANING}
    first = pc.first(LAPTOP)
    first.begin("large")
    assert states(await over(first)) == {"speech": "done", "model": "done"}
    assert not pc.ran
    assert "/api/pull" not in pc.net.asked
    assert "/api/create" not in pc.net.asked


async def test_a_broken_connection_goes_on(pc: PC) -> None:
    pc.net.running, pc.net.cut_off = True, 2
    first = pc.first()
    first.begin("small")
    assert states(await over(first))["model"] == "done"
    assert any(s["note"].startswith("The connection broke") for t in pc.told for s in t["steps"])


async def test_after_a_restart_it_goes_on_and_then_never_again(pc: PC) -> None:
    pc.net.running, pc.net.cut_off = True, 99
    first = pc.first()
    first.begin("small")
    state = await over(first)
    assert states(state)["model"] == "failed"
    assert state["needed"]
    pc.net.cut_off = 0
    again = pc.first()
    again.go_on()
    assert states(await over(again)) == {"speech": "done", "ollama": "done", "model": "done"}
    assert pc.speech == 1  # that part was done
    third = pc.first()
    third.go_on()
    assert not third.needed
    assert not third.state()["steps"]


async def test_try_again_on_the_page(pc: PC) -> None:
    pc.net.running, pc.net.cut_off = True, 99
    first = pc.first()
    first.begin("small")
    await over(first)
    pc.net.cut_off = 0
    first.begin("again")
    assert not (await over(first))["needed"]


async def test_an_installer_that_ollama_did_not_sign_is_never_started(pc: PC) -> None:
    pc.signed = False
    first = pc.first()
    first.begin("small")
    state = await over(first)
    assert states(state) == {"speech": "done", "ollama": "failed", "model": "waiting"}
    assert "not signed" in state["steps"][1]["note"]
    assert not pc.ran
    assert not (pc.settings.data_dir / "OllamaSetup.exe").exists()
    assert "did not arrive" in first.excuse()


async def test_what_it_says_while_the_model_is_on_its_way(pc: PC) -> None:
    first = pc.first()
    assert first.excuse() == ""
    first.begin("small")
    assert "still on its way" in first.excuse()
    await over(first)
    assert first.excuse() == ""
    await asyncio.sleep(0)
    none = pc.first(TINY)
    none.begin("none")
    state = await over(none)
    assert states(state) == {"speech": "done"}
    assert "no language model" in none.excuse()


async def test_what_does_not_fit_is_refused(pc: PC) -> None:
    with pytest.raises(SetupError, match="cannot run"):
        pc.first(TINY).begin("large")
    with pytest.raises(SetupError, match="free"):
        pc.first(Machine(15.8, "", 0, 5)).begin("large")
    assert pc.prefs.get(CHOICE) is None


async def test_the_graphics_card_comes_last_and_may_fail(
    pc: PC, monkeypatch: pytest.MonkeyPatch
) -> None:
    packages = pc.tmp / "packages.cmd"
    packages.touch()
    monkeypatch.setattr(first_start, "PACKAGES", packages)
    monkeypatch.setattr(first_start, "_run_hidden", lambda command: int("graphics" in command))
    pc.net.running = True
    pc.ollama.app.parent.mkdir()
    pc.ollama.app.touch()
    first = pc.first(LAPTOP)
    first.begin("large")
    state = await over(first)
    assert states(state) == {"speech": "done", "model": "done", "graphics": "failed"}
    assert not state["needed"]  # the chat comes anyway
    again = pc.first(LAPTOP)
    again.go_on()
    assert not again.state()["steps"]  # 1.4 GB are not fetched at every start


async def test_a_download_goes_on_where_it_stopped(tmp_path: Path) -> None:
    whole = bytes(range(256)) * 8
    file = tmp_path / "big.exe"
    file.with_suffix(".part").write_bytes(whole[:700])

    def serve(request: httpx.Request) -> httpx.Response:
        start = int(request.headers["range"].removeprefix("bytes=").rstrip("-"))
        return httpx.Response(206, content=whole[start:])

    told: list[int] = []
    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as http:
        await fetch(http, "https://example.com/big.exe", file, told.append)
    assert file.read_bytes() == whole
    assert told[-1] == len(whole)
    assert not file.with_suffix(".part").exists()


def test_speech_is_ready_only_when_all_of_it_is_there(pc: PC) -> None:
    models = pc.settings.models_dir
    assert not speech_ready(pc.settings)
    for name in (
        "whisper/models--Systran--faster-whisper-small.en/snapshots/abc/model.bin",
        f"piper/{pc.settings.tts.piper_voice}.onnx",
        f"piper/{pc.settings.tts.piper_voice}.onnx.json",
        f"openwakeword/{pc.settings.voice.wake_word}_v0.1.onnx",
    ):
        (models / name).parent.mkdir(parents=True, exist_ok=True)
        (models / name).touch()
        assert not speech_ready(pc.settings)
    (models / "openwakeword" / "silero_vad.onnx").touch()
    assert speech_ready(pc.settings)


def test_who_signed_it() -> None:
    assert _organisation("CN=Ollama Inc., O=Ollama Inc., L=Toronto, C=CA") == "Ollama Inc."
    assert _organisation('CN="A, B", O="A, B", C=CA') == "A, B"
    assert _organisation("CN=Ollama Inc., C=CA") == ""


# The page


@contextmanager
def served(make_app: MakeApp, pc: PC | None) -> Iterator[tuple[TestClient, Runtime]]:
    hub = WebHub()
    h = make_app(channel=FirstAnswerChannel(WebChannel(hub)))
    runtime = Runtime(h.app, hub)
    if pc is not None:
        runtime.first = pc.first(changed=hub.broadcast)
    server = create_server(
        runtime, token="program", hosts=("127.0.0.1", "testserver"), ui_token="page", port=8765
    )
    with TestClient(server, base_url="http://127.0.0.1:8765") as client:
        yield client, runtime


def test_the_page_comes_instead_of_the_chat_until_it_is_done(make_app: MakeApp, pc: PC) -> None:
    with served(make_app, pc) as (client, runtime):
        assert "<title>Setting up Jarvis</title>" in client.get("/").text
        assert "<title>Jarvis chat</title>" in client.get("/?chat=1").text
        pc.prefs.set(CHOICE, "none")
        assert runtime.first is not None
        assert not runtime.first.needed
        assert "<title>Jarvis chat</title>" in client.get("/").text
    with served(make_app, None) as (client, _):
        assert "<title>Jarvis chat</title>" in client.get("/").text


def test_your_yes_on_the_page(make_app: MakeApp, pc: PC) -> None:
    origin = {"origin": "http://127.0.0.1:8765"}
    with (
        served(make_app, pc) as (client, _),
        client.websocket_connect("/ws?token=page", headers=origin) as ws,
    ):
        assert ws.receive_json()["type"] == "hello"
        ws.send_json({"type": "setup"})
        assert ws.receive_json()["needed"] is True
        ws.send_json({"type": "setup", "start": "huge"})
        assert ws.receive_json() == {
            "type": "setup_error",
            "message": "This PC cannot run that one.",
        }
        ws.send_json({"type": "setup", "start": "none"})
        for _ in range(20):  # a page that never hears the end must fail here, not wait
            ws.send_json({"type": "setup"})
            state = ws.receive_json()
            assert state["type"] == "setup"
            if not state["needed"] and not state["running"]:
                break
        assert state["speech"] is True


def test_only_a_program_of_yours_can_ask_it_to_leave(make_app: MakeApp) -> None:
    left: list[bool] = []
    with served(make_app, None) as (client, runtime):
        allowed = {"authorization": "Bearer program"}
        assert client.post("/quit", headers=allowed).status_code == 403  # not running as a server
        runtime.leave = lambda: left.append(True)
        for wrong in ({}, {"authorization": "Bearer page"}, allowed | {"origin": "http://x"}):
            assert client.post("/quit", headers=wrong).status_code == 403
        assert not left
        assert client.post("/quit", headers=allowed).json() == {"leaving": True}
        assert left == [True]


def test_what_is_written_for_the_installer() -> None:
    """The names that the installer, the update, and the code have to agree on."""
    script = (config.REPO_ROOT / "packaging" / "jarvis.iss").read_text("utf-8")
    assert "-m jarvis quit" in script
    assert f"-m jarvis {startup.SERVE_ARGS.split('-m jarvis ')[1]}" in script
    assert "OutputBaseFilename=JarvisSetup-{#Version}" in script
    assert "{userstartup}\\Jarvis" in script  # the same shortcut as `jarvis startup enable`
    assert config.PACKAGES.name in script
    packages = (config.REPO_ROOT / "packaging" / config.PACKAGES.name).read_text("utf-8")
    assert '"graphics"' in packages
