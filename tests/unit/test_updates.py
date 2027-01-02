"""New versions of an installed Jarvis (ADR-183)."""

from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path
from typing import Any

import httpx
import pytest

from jarvis import __version__
from jarvis import updates as module
from jarvis.core.fast_path import fast_call
from jarvis.updates import FILES, LATEST, UpdateError, Updates, newer
from tests.conftest import MakeApp

SETUP = b"the new installer"


def release(version: str = "99.1.0", **changes: Any) -> dict[str, Any]:
    name = f"JarvisSetup-{version}.exe"
    asset = {
        "name": name,
        "browser_download_url": f"{FILES}v{version}/{name}",
        "digest": "sha256:" + hashlib.sha256(SETUP).hexdigest(),
    }
    return {"tag_name": f"v{version}", "assets": [asset | changes]}


def server(latest: dict[str, Any] | None, file: bytes = SETUP) -> httpx.AsyncClient:
    def answer(request: httpx.Request) -> httpx.Response:
        if str(request.url) == LATEST:
            return httpx.Response(200, json=latest) if latest else httpx.Response(404)
        return httpx.Response(200, content=file)

    return httpx.AsyncClient(transport=httpx.MockTransport(answer))


def test_only_a_newer_one_from_this_project_with_a_checksum() -> None:
    found = newer(release("1.10.0"), than="1.9.3")
    assert found is not None
    assert found.version == "1.10.0"
    assert newer(release("1.9.3"), than="1.9.3") is None
    assert newer(release("1.8.9"), than="1.9.3") is None
    assert newer(release() | {"prerelease": True}) is None
    assert newer(release() | {"draft": True}) is None
    assert newer(release(digest=None)) is None
    assert newer(release(name="Something.exe")) is None
    elsewhere = "https://github.com/someone/JARVIS/releases/download/v99.1.0/JarvisSetup-99.1.0.exe"
    assert newer(release(browser_download_url=elsewhere)) is None


async def test_it_fetches_checks_and_starts(tmp_path: Path) -> None:
    started: list[Path] = []
    updates = Updates(tmp_path, http=server(release()), start=started.append)
    assert await updates.install() == "99.1.0"
    assert started == [tmp_path / "JarvisSetup-99.1.0.exe"]
    assert started[0].read_bytes() == SETUP


async def test_another_file_is_never_started(tmp_path: Path) -> None:
    started: list[Path] = []
    updates = Updates(tmp_path, http=server(release(), b"something else"), start=started.append)
    with pytest.raises(UpdateError, match="not the file"):
        await updates.install()
    assert not started
    assert not (tmp_path / "JarvisSetup-99.1.0.exe").exists()


async def test_no_release_yet_and_no_internet(tmp_path: Path) -> None:
    assert await Updates(tmp_path, http=server(None)).look() is None
    with pytest.raises(UpdateError, match="newest"):
        await Updates(tmp_path, http=server(None)).install()

    def gone(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline")

    offline = httpx.AsyncClient(transport=httpx.MockTransport(gone))
    with pytest.raises(UpdateError, match="reach GitHub"):
        await Updates(tmp_path, http=offline).look()


async def test_it_looks_once_a_day_and_says_it_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = tmp_path / "JarvisSetup-1.0.0.exe"
    old.touch()
    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)
        if len(slept) == 4:
            raise asyncio.CancelledError

    monkeypatch.setattr(module.asyncio, "sleep", sleep)
    found: list[bool] = []
    updates = Updates(tmp_path, http=server(release()), found=lambda: found.append(True))
    with pytest.raises(asyncio.CancelledError):
        await updates.watch()
    assert slept == [120.0, 86400.0, 86400.0, 86400.0]
    assert found == [True]
    assert not old.exists()


@pytest.mark.parametrize(
    ("said", "tool"),
    [
        ("update yourself", "update_jarvis"),
        ("are you up to date", "check_for_update"),
        ("which version are you", "check_for_update"),
    ],
)
def test_by_voice(said: str, tool: str) -> None:
    call = fast_call(said)
    assert call is not None
    assert call[0] == tool


async def test_the_tools(make_app: MakeApp, tmp_path: Path) -> None:
    h = make_app()
    result = await h.app.agent.run_turn("which version are you")
    assert f"version {__version__}, from the project folder" in result.text
    started: list[Path] = []
    h.app.services.updates = Updates(tmp_path, http=server(release()), start=started.append)
    result = await h.app.agent.run_turn("are you up to date")
    assert "99.1.0 is there" in result.text
    assert not started
    h.channel._confirm = False
    await h.app.agent.run_turn("update yourself")
    assert not started
    h.channel._confirm = True
    result = await h.app.agent.run_turn("update yourself")
    assert "99.1.0" in result.text
    assert len(started) == 1
