"""The phone app in an emulator: linked to a PC that this script plays (Phase 58), with --alone in
airplane mode with its own model (Phase 59), or with --everywhere in awkward places (Phase 61).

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

from jarvis.link.keys import Invitation, Phone, certificate
from jarvis.link.server import create_link_server

APP = "io.github.preeyastumulu.jarvis"
SERVICE = f"{APP}/{APP}.phone.JarvisService"
FILES = f"/sdcard/Android/data/{APP}/files"
PC_FROM_EMULATOR = "10.0.2.2"
PORT = 8766
LONG_ANSWER = f"It begins here. {'There is a lot to say about this. ' * 30}and it ends here."


class MadeUpPc:
    def __init__(self) -> None:
        self.own = certificate(Path(tempfile.mkdtemp()))
        self.invitation = Invitation()
        self.phone: Phone | None = None
        self.token = "a-token-for-the-check"
        self.asked: list[tuple[str, Any]] = []
        self.server = self.serve()

    def serve(self) -> uvicorn.Server:
        server = uvicorn.Server(
            uvicorn.Config(
                create_link_server(self), host="0.0.0.0", port=PORT, log_level="warning",
                ssl_certfile=str(self.own.file), ssl_keyfile=str(self.own.key),
            )
        )  # fmt: skip
        threading.Thread(target=server.run, daemon=True).start()
        while not server.started:
            time.sleep(0.05)
        return server

    def away(self) -> None:
        """Turned off, as a PC is at night, and on again."""
        time.sleep(1)
        self.server.should_exit = self.server.force_exit = True
        time.sleep(45)
        self.server = self.serve()

    def code(self) -> list[str]:
        """What the code on the screen says, for the test."""
        link = self.invitation.link("Check-PC", [PC_FROM_EMULATOR], PORT, self.own.pin)
        return ["-e", "code", base64.urlsafe_b64encode(link.encode()).decode().rstrip("=")]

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
        if "nobody answers" in text:
            await asyncio.sleep(600)
        if "you go away" in text:
            threading.Thread(target=self.away, daemon=True).start()
            return "Goodbye for a while."
        return LONG_ANSWER if "a long answer" in text else "Twelve times twelve is 144."

    async def facts(self, task: str) -> list[str]:
        self.asked.append(("about", task))
        return ["Likes short answers"]

    async def complete(self, request: dict[str, Any]) -> dict[str, Any]:
        prompt = request["messages"][-1]["content"]
        self.asked.append(("step", prompt))
        if "in Try Chat that" in prompt:
            return {"choices": [{"message": {"content": json.dumps(chat(prompt))}}]}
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


def chat(prompt: str) -> dict[str, Any]:
    """What a model does to send a message in the little chat app that comes with the test."""
    message = re.search(r"Task from the user: .*? in Try Chat that (.*)", prompt)
    field = re.search(r'\[(\d+)\] field "Message"', prompt)
    send = re.search(r'\[(\d+)\] button "Send"', prompt)
    log = prompt.split("Steps so far:")[-1].split("<screen")[0].splitlines()
    done = "\n".join(line for line in log if "not done" not in line and "failed" not in line)
    if "open Try Chat" not in done:
        return {"do": "open", "app": "Try Chat"}
    if field is None or send is None or message is None:
        return {"do": "wait"}
    if 'type "' not in done:
        return {"do": "type", "id": int(field[1]), "text": message[1]}
    if 'tap "Send' not in done:
        return {"do": "tap", "id": int(send[1])}
    return {"do": "done", "say": "Your message is sent."}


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


def off() -> None:
    """Jarvis is off, and Android knows it. A test kills the app when it begins and when it ends. If
    Android was just turning its service on, Android 10 waits for it for ever. It only stops waiting
    when the app is ended this way while the service is still on, so that comes first."""
    for _ in range(3):
        adb("shell", "am", "force-stop", APP)
        time.sleep(1)
        adb("shell", "settings", "delete", "secure", "enabled_accessibility_services")
        time.sleep(2)
        waits = re.findall(r"Binding services:(.*)", adb("shell", "dumpsys", "accessibility"))
        if not any(APP in line for line in waits):
            return
        adb("shell", "settings", "put", "secure", "enabled_accessibility_services", SERVICE)
        time.sleep(1)


def run(test: str, *more: str, timeout_s: float) -> str:
    off()
    adb("shell", "rm", "-rf", FILES)
    adb("shell", "input", "keyevent", "KEYCODE_HOME")
    time.sleep(20)  # a phone that has just started is busy with itself
    return adb(
        "shell", "am", "instrument", "-w", "-e", "class", f"{APP}.{test}", *more,
        f"{APP}.test/androidx.test.runner.AndroidJUnitRunner", timeout_s=timeout_s,
    )  # fmt: skip


def brief(said: str) -> str:
    """The test tells every failure twice, with its whole way through Android."""
    first = said.split("\nTime:")[0].splitlines()
    lines = [line for line in first if not re.match(r"\s+at (?!.*PhoneTest)", line)]
    return "\n".join(lines).strip()[:6000]


def errors() -> str:
    return adb("logcat", "-d", "-t", "200", "AndroidRuntime:E", "DEBUG:F", "System.err:W", "*:S")


def wifi() -> str:
    """The phone loads its model over Wi-Fi only. Now and then the emulator starts without."""
    adb("shell", "svc", "wifi", "enable")
    for _ in range(60):
        state = adb("shell", "cmd", "wifi", "status")
        if "Wifi is connected to" in state:
            return ""
        time.sleep(2)
        adb("shell", "cmd", "wifi", "connect-network", "AndroidWifi", "open")
    return f"The emulator has no Wi-Fi: {state.strip()[:300]}"


def alone(out: Path) -> int:
    if trouble := wifi():
        return tell(out, [trouble], good=False)
    said = run("OnAPhoneTest#alone", timeout_s=2000)
    for name in adb("shell", "ls", FILES).split():
        if name.endswith((".jpg", ".txt")):  # not the model
            adb("pull", f"{FILES}/{name}", str(out))
    notes = out / "alone.txt"
    lines = [said.strip()[-1500:], "", notes.read_text("utf-8") if notes.exists() else "no notes"]
    return tell(out, lines, "OK (1 test)" in said)


def main() -> int:
    out = Path("phone-check")
    out.mkdir(exist_ok=True)
    check = alone if "--alone" in sys.argv else everywhere if "--everywhere" in sys.argv else linked
    return check(out)


def linked(out: Path) -> int:
    pc = MadeUpPc()
    said = run("OnAPhoneTest#linkedAndUsed", *pc.code(), timeout_s=300)
    adb("pull", f"{FILES}/.", str(out))
    lines = [brief(said), "", "What reached the PC:"]
    lines += [f"{kind}: {' '.join(str(what).split())[:700]}" for kind, what in pc.asked]
    good = "OK (1 test)" in said and [kind for kind, _ in pc.asked][:2] == ["ask", "about"]
    return tell(out, lines, good)


def everywhere(out: Path) -> int:
    """What must work on every phone. Then what Android does to apps: it ends them, and restarts."""
    pc = MadeUpPc()
    said = run("AnyPhoneTest#everywhere", *pc.code(), timeout_s=1200)
    adb("pull", f"{FILES}/.", str(out))
    notes = out / "everywhere.txt"
    lines = [brief(said), "", notes.read_text("utf-8") if notes.exists() else "no notes"]
    good = "OK (1 test)" in said
    if pc.phone is not None:  # linked, so the rest can be tried whatever else went wrong
        off()
        adb("shell", "settings", "put", "secure", "enabled_accessibility_services", SERVICE)
        first = alive("turned on", lines)
        for signal in ("-9", "-15"):  # Android 12 and 13 do not let a shell send the first one
            if first and first in adb("shell", "pidof", APP).split():
                if said := adb("shell", "run-as", APP, "kill", signal, first).strip():
                    lines.append(f"ending it with {signal}: {said[:200]}")
                time.sleep(1)
        second = alive("ended by Android", lines, other_than=first)
        adb("reboot")
        adb("wait-for-device")
        third = alive("the phone was restarted", lines, seconds=300)
        adb("shell", "input", "keyevent", "KEYCODE_WAKEUP")
        adb("shell", "wm", "dismiss-keyguard")
        said = run("AnyPhoneTest#again", timeout_s=300)
        lines.append(f"after the restart: {brief(said)[-800:]}")
        good = good and bool(first and second and third) and "OK (1 test)" in said
    return tell(out, lines, good)


def alive(why: str, lines: list[str], other_than: str = "", seconds: int = 90) -> str:
    """Jarvis's process, once it is there and Android has bound its service."""
    began = time.monotonic()
    while time.monotonic() - began < seconds:
        there = adb("shell", "pidof", APP).split()
        state = adb("shell", "dumpsys", "accessibility")
        new = [pid for pid in there if pid.isdigit() and pid != other_than]
        if new and "Service[label=Jarvis" in state:
            lines.append(f"{why}: there after {time.monotonic() - began:.0f} s")
            return new[0]
        time.sleep(1)
    lines.append(f"{why}: not there after {seconds} s. Running: {there}, before: {other_than}")
    lines += re.findall(r".*[Ss]ervices:.*", adb("shell", "dumpsys", "accessibility"))[:6]
    return ""


def tell(out: Path, lines: list[str], good: bool) -> int:
    if not good:
        lines += ["", errors()[-1500:]]
    (out / "results.txt").write_text("\n".join(lines), "utf-8")
    print("\n".join(lines))
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
