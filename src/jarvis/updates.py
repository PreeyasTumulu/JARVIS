"""New versions of an installed Jarvis (ADR-183).

Once a day it asks GitHub for the latest release, and that is all it sends: nothing about you or
the PC. A newer one shows in the tray menu and is never installed without your yes. The file has to
come from this project's own releases and match the checksum GitHub gives for it.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import httpx

from jarvis import __version__
from jarvis.first_start import fetch

log = logging.getLogger(__name__)

PROJECT = "PreeyasTumulu/JARVIS"
LATEST = f"https://api.github.com/repos/{PROJECT}/releases/latest"
FILES = f"https://github.com/{PROJECT}/releases/download/"
FIRST_LOOK_S = 120.0  # the start of Jarvis is for you
LOOK_AGAIN_S = 24 * 3600.0
_NAME = re.compile(r"JarvisSetup-\d+\.\d+\.\d+\.exe")
_DIGEST = re.compile(r"sha256:([0-9a-f]{64})")


class UpdateError(Exception):
    """In plain words."""


@dataclass(frozen=True)
class Release:
    version: str
    url: str
    sha256: str


def numbers(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", version)[:3])


def newer(release: dict[str, object], than: str = __version__) -> Release | None:
    """The release as GitHub describes it, if it is one for us."""
    version = str(release.get("tag_name") or "").removeprefix("v")
    if release.get("draft") or release.get("prerelease") or numbers(version) <= numbers(than):
        return None
    assets = release.get("assets")
    for asset in assets if isinstance(assets, list) else []:
        digest = _DIGEST.fullmatch(str(asset.get("digest") or ""))
        url = str(asset.get("browser_download_url") or "")
        if _NAME.fullmatch(str(asset.get("name"))) and digest and url.startswith(FILES):
            return Release(version, url, digest[1])
    return None


class Updates:
    def __init__(
        self,
        folder: Path,
        *,
        http: httpx.AsyncClient | None = None,
        start: Callable[[Path], None] | None = None,
        found: Callable[[], None] = lambda: None,
    ) -> None:
        self._folder = folder
        self._http = http or httpx.AsyncClient(follow_redirects=True, timeout=30)
        self._start = start or start_installer
        self._found = found
        self._installing = asyncio.Lock()
        self.newest: Release | None = None

    async def look(self) -> Release | None:
        try:
            headers = {"Accept": "application/vnd.github+json"}
            answer = await self._http.get(LATEST, headers=headers)
            if answer.status_code == httpx.codes.NOT_FOUND:
                return None  # there is no release yet
            answer.raise_for_status()
            self.newest = newer(answer.json())
        except (httpx.HTTPError, ValueError) as exc:
            raise UpdateError("I can't reach GitHub to look for a new version.") from exc
        return self.newest

    async def watch(self) -> None:
        """Runs as long as Jarvis does."""
        self._tidy_up()
        await asyncio.sleep(FIRST_LOOK_S)
        while True:
            try:
                before = self.newest
                if await self.look() not in (None, before):
                    self._found()
            except UpdateError as exc:
                log.info("%s", exc)
            except Exception:
                log.exception("Looking for a new version failed")
            await asyncio.sleep(LOOK_AGAIN_S)

    async def install(self) -> str:
        """After your yes: fetch it, check it, and start it. It asks this Jarvis to leave, puts the
        new one in place, and starts that. Returns the version."""
        async with self._installing:
            release = self.newest or await self.look()
            if release is None:
                raise UpdateError("This is the newest version already.")
            file = self._folder / release.url.rsplit("/", 1)[1]
            try:
                await fetch(self._http, release.url, file, lambda _done: None)
            except (httpx.HTTPError, OSError) as exc:
                raise UpdateError("The download did not work. Is the PC online?") from exc
            if await asyncio.to_thread(_sha256, file) != release.sha256:
                file.unlink()
                raise UpdateError("The download is not the file it should be, so I deleted it.")
            self._start(file)
            return release.version

    async def close(self) -> None:
        await self._http.aclose()

    def _tidy_up(self) -> None:
        """The installer of the version that runs now has done its work."""
        for file in self._folder.glob("JarvisSetup-*"):
            try:
                file.unlink()
            except OSError:  # it is still on its last steps
                log.info("%s stays until next time", file.name)


def _sha256(file: Path) -> str:
    with file.open("rb") as data:
        return hashlib.file_digest(data, "sha256").hexdigest()


def start_installer(file: Path) -> None:
    flags = getattr(subprocess, "DETACHED_PROCESS", 0)
    flags |= getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen([str(file), "/SILENT", "/NORESTART"], creationflags=flags, close_fds=True)
