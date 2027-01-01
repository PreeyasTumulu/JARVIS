"""The phone app in an emulator, linked to a PC that this script plays (Phase 58).

The server, the certificate, and the code are the real ones (src/jarvis/link). Only what stands
behind them is made up: two answers, one thing it knows about you, and a model that knows its two
steps. Needs adb with one phone on it, and both APKs installed (.github/workflows/android.yml).
"""

from __future__ import annotations

import base64
import json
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
        step = {"do": "open", "app": "Settings"}
        if "App: Settings" in prompt or "open Settings" in prompt:
            step = {"do": "done", "say": "Here is your storage."}
        return {"choices": [{"message": {"content": json.dumps(step)}}]}


def adb(*args: str, timeout_s: float = 300) -> str:
    done = subprocess.run(
        ["adb", *args], capture_output=True, text=True, timeout=timeout_s, check=False
    )
    return done.stdout + done.stderr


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


def main() -> int:
    out = Path("phone-check")
    out.mkdir(exist_ok=True)
    pc = MadeUpPc()
    own = certificate(Path(tempfile.mkdtemp()))
    serve(pc, own)
    link = pc.invitation.link("Check-PC", [PC_FROM_EMULATOR], PORT, own.pin)
    adb("shell", "rm", "-rf", f"/sdcard/Android/data/{APP}/files")
    adb("shell", "input", "keyevent", "KEYCODE_HOME")
    time.sleep(20)  # a phone that has just started is busy with itself
    said = adb(
        "shell", "am", "instrument", "-w", "-e", "code",
        base64.urlsafe_b64encode(link.encode()).decode().rstrip("="),
        f"{APP}.test/androidx.test.runner.AndroidJUnitRunner",
    )  # fmt: skip
    adb("pull", f"/sdcard/Android/data/{APP}/files/.", str(out))
    lines = [said.strip()[-3000:], "", "What reached the PC:"]
    lines += [f"{kind}: {' '.join(str(what).split())[:700]}" for kind, what in pc.asked]
    good = "OK (1 test)" in said and [kind for kind, _ in pc.asked][:2] == ["ask", "about"]
    if not good:
        lines += ["", adb("logcat", "-d", "-t", "200", "AndroidRuntime:E", "System.err:W", "*:S")]
    (out / "results.txt").write_text("\n".join(lines), "utf-8")
    print("\n".join(lines))
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
