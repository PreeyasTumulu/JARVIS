"""Start Jarvis at login, or with a key: shortcuts in your own folders (no registry edits, ADR-047).

The shortcut runs uv's windowless launcher, `uvw run --project <repo> ... pythonw -m jarvis serve
--tray --wake`, so the environment is synced after a `git pull` and no console
window opens. Without uvw it falls back to the project's own pythonw.

The second shortcut goes in the Start menu and has a key of its own. Windows itself listens for
that key, so it works when Jarvis is not running: it starts Jarvis, or brings up the chat window
when it is (ADR-117).
"""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from jarvis.config import PACKAGES, REPO_ROOT
from jarvis.platform.known_folders import known_folder

SHORTCUT = "Jarvis.lnk"
SERVE_ARGS = "-m jarvis serve --tray --wake"
OPEN_ARGS = "-m jarvis open"
OPEN_KEY = "ctrl+alt+o"
MINIMIZED = 7  # SW_SHOWMINNOACTIVE: nothing pops up at login


@dataclass(frozen=True)
class Launcher:
    target: str
    arguments: str
    folder: str
    hotkey: str = ""


def shortcut_path(folder: Path | None = None) -> Path:
    return (folder or known_folder("startup")) / SHORTCUT


def start_menu_path(folder: Path | None = None) -> Path:
    return (folder or known_folder("programs")) / SHORTCUT


def windows_hotkey(text: str) -> str:
    """ "ctrl+alt+o" the way a shortcut stores it. Windows takes only Ctrl+Alt with a letter,
    digit, or F key there (Shift may join them)."""
    parts = [part.strip().casefold() for part in text.split("+")]
    *modifiers, key = parts
    allowed = (len(key) == 1 and key.isalnum()) or (key[:1] == "f" and key[1:].isdigit())
    if not {"ctrl", "alt"} <= set(modifiers) <= {"ctrl", "alt", "shift"} or not allowed:
        raise ValueError(f"'{text}' cannot start a shortcut. Use ctrl+alt and a letter or F key.")
    return "+".join(part.upper() for part in parts)


def start_detached(launch: Launcher) -> None:
    """Start Jarvis so that it outlives whatever started it."""
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
        subprocess, "CREATE_NEW_PROCESS_GROUP", 0
    )
    subprocess.Popen(
        f'"{launch.target}" {launch.arguments}',
        cwd=launch.folder,
        creationflags=flags,
        close_fds=True,
    )


def launcher(project: Path = REPO_ROOT, args: str = SERVE_ARGS, hotkey: str = "") -> Launcher:
    uvw = None if PACKAGES.exists() else shutil.which("uvw")  # the installer looks after packages
    if uvw:
        arguments = f'run --project "{project}" --extra voice --extra piper pythonw {args}'
        return Launcher(uvw, arguments, str(project), hotkey)
    pythonw = project / ".venv" / "Scripts" / "pythonw.exe"
    return Launcher(str(pythonw), args, str(project), hotkey)


def write_shortcut(path: Path, launch: Launcher) -> None:
    import comtypes.client

    shell = comtypes.client.CreateObject("WScript.Shell", dynamic=True)
    link = shell.CreateShortcut(str(path))
    link.TargetPath = launch.target
    link.Arguments = launch.arguments
    link.WorkingDirectory = launch.folder
    link.WindowStyle = MINIMIZED
    link.Description = "Jarvis, your local assistant"
    if launch.hotkey:
        link.Hotkey = launch.hotkey
    link.Save()


def read_shortcut(path: Path) -> Launcher | None:
    if not path.exists():
        return None
    import comtypes.client

    shell = comtypes.client.CreateObject("WScript.Shell", dynamic=True)
    link = shell.CreateShortcut(str(path))
    return Launcher(
        str(link.TargetPath),
        str(link.Arguments),
        str(link.WorkingDirectory),
        str(link.Hotkey or "").strip("+"),
    )
