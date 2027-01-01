"""The phone app in an emulator: linked to a PC that this script plays (Phase 58), or, with
--alone, in airplane mode with its own model (Phase 59).

The server, the certificate, and the code are the real ones (src/jarvis/link). Only what stands
behind them is made up: two answers, one thing it knows about you, and a model that knows its two
steps. Needs adb with one phone on it, and both APKs installed (.github/workflows/android.yml).
"""

from __future__ import annotations

import asyncio
import base64
import json
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

import uvicorn

from jarvis.link.keys import Certificate, Invitation, Phone, certificate
from jarvis.link.server import create_link_server

APP = "io.github.preeyastumulu.jarvis"
FILES = f"/sdcard/Android/data/{APP}/files"
PC_FROM_EMULATOR = "10.0.2.2"
PORT = 8766


class MadeUpPc:
    def __init__(self) -> None:
        self.invitation = Invitation()
        self.phone: Phone | None = None
        self.token = "a-token-for-the-check"
        self.asked: list[tuple[str, Any]] = []

    def accept(self, code: str, name: str) -> tuple[Phone, str] | None:
        if not self.invitation.accept(code):
            return None
        self.phone = Phone("1", name, "", "")
        return self.phone, self.token

    def whose(self, token: str) -> Phone | None:
        return self.phone if token == self.token else None

    def leave(self, _phone: Phone) -> None:
        self.asked.append(("unlink", ""))
        self.phone = None

    def about_me(self) -> dict[str, Any]:
        return {"pc": "Check-PC", "hosts": [PC_FROM_EMULATOR], "port": PORT}

    async def ask(self, _phone: Phone, text: str) -> str:
        self.asked.append(("ask", text))
        return "Twelve times twelve is 144."

    async def facts(self, task: str) -> list[str]:
        self.asked.append(("about", task))
        return ["Likes short answers"]

    async def complete(self, request: dict[str, Any]) -> dict[str, Any]:
        prompt = request["messages"][-1]["content"]
        self.asked.append(("step", prompt))
        done = prompt.split("Steps so far:")[-1].split("<screen")[0]
        row = re.search(r'\[(\d+)\] \S+ "(?:Network|Connected|Apps|Notifications|Battery)', prompt)
        step: dict[str, Any] = {"do": "wait"}
        if "my finger" in prompt:
            threading.Thread(target=finger, args=(self.asked,), daemon=True).start()
        elif "tap" in done.casefold():
            step = {"do": "done", "say": "Here is your storage."}
        elif "open Settings" not in done:
            step = {"do": "open", "app": "Settings"}
        elif row:
            step = {"do": "tap", "id": int(row[1])}
        else:
            await asyncio.sleep(3)  # the emulator is slow to draw Settings
        return {"choices": [{"message": {"content": json.dumps(step)}}]}


def adb(*args: str, timeout_s: float = 300) -> str:
    done = subprocess.run(
        ["adb", *args], capture_output=True, text=True, timeout=timeout_s, check=False
    )
    return done.stdout + done.stderr


def finger(told: list[tuple[str, Any]]) -> None:
    """A touch on the glass: through the emulator's own touchscreen, not through Android."""
    size = re.findall(r"(\d+)x(\d+)", adb("shell", "wm", "size"))[-1]
    x, y = (str(int(side) * 3 // 10) for side in size)  # beside the orb, above the card
    for pressed in ("1", "0"):
        told.append((f"finger at {x}, {y}", adb("emu", "event", "mouse", x, y, "0", pressed)))
        time.sleep(0.1)


def serve(pc: MadeUpPc, own: Certificate) -> None:
    server = uvicorn.Server(
        uvicorn.Config(
            create_link_server(pc), host="0.0.0.0", port=PORT, log_level="warning",
            ssl_certfile=str(own.file), ssl_keyfile=str(own.key),
        )
    )  # fmt: skip
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)


def run(test: str, *more: str, timeout_s: float) -> str:
    adb("shell", "rm", "-rf", FILES)
    adb("shell", "input", "keyevent", "KEYCODE_HOME")
    time.sleep(20)  # a phone that has just started is busy with itself
    return adb(
        "shell", "am", "instrument", "-w", "-e", "class", f"{APP}.OnAPhoneTest#{test}", *more,
        f"{APP}.test/androidx.test.runner.AndroidJUnitRunner", timeout_s=timeout_s,
    )  # fmt: skip


def errors() -> str:
    return adb("logcat", "-d", "-t", "200", "AndroidRuntime:E", "DEBUG:F", "System.err:W", "*:S")


def alone(out: Path) -> int:
    said = run("alone", timeout_s=2000)
    for name in adb("shell", "ls", FILES).split():
        if name.endswith((".jpg", ".txt")):  # not the model
            adb("pull", f"{FILES}/{name}", str(out))
    notes = out / "alone.txt"
    lines = [said.strip()[-1500:], "", notes.read_text("utf-8") if notes.exists() else "no notes"]
    good = "OK (1 test)" in said
    if not good:
        lines += ["", errors()[-1500:]]
    (out / "results.txt").write_text("\n".join(lines), "utf-8")
    print("\n".join(lines))
    return 0 if good else 1


def main() -> int:
    out = Path("phone-check")
    out.mkdir(exist_ok=True)
    return alone(out) if "--alone" in sys.argv else linked(out)


def linked(out: Path) -> int:
    pc = MadeUpPc()
    own = certificate(Path(tempfile.mkdtemp()))
    serve(pc, own)
    link = pc.invitation.link("Check-PC", [PC_FROM_EMULATOR], PORT, own.pin)
    code = base64.urlsafe_b64encode(link.encode()).decode().rstrip("=")
    said = run("linkedAndUsed", "-e", "code", code, timeout_s=300)
    adb("pull", f"{FILES}/.", str(out))
    lines = [said.strip()[-3000:], "", "What reached the PC:"]
    lines += [f"{kind}: {' '.join(str(what).split())[:700]}" for kind, what in pc.asked]
    good = "OK (1 test)" in said and [kind for kind, _ in pc.asked][:2] == ["ask", "about"]
    if not good:
        lines += ["", errors()]
    (out / "results.txt").write_text("\n".join(lines), "utf-8")
    print("\n".join(lines))
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
