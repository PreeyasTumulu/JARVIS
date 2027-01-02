"""Install Jarvis the way a stranger does, on a Windows that has never seen it, and use it.

    python scripts/installer_check.py JarvisSetup-2.0.0.exe --newer JarvisSetup-9.0.0.exe

Runs only on GitHub's Windows machines: it installs, updates, and removes the real thing. No
Python of Jarvis's is used here, so nothing that happens to be on this machine can help. Every
result is a line in install-results.txt.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any, NoReturn

LOCAL = Path(os.environ.get("LOCALAPPDATA", ""))
APP = LOCAL / "Programs" / "Jarvis"
DATA = LOCAL / "Jarvis"
PYTHON = APP / ".venv" / "Scripts" / "python.exe"
STARTUP = Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs/Startup"
LINES: list[str] = []
BEGAN = time.monotonic()


def tell(line: str) -> None:
    line = f"{(time.monotonic() - BEGAN) / 60:5.1f} min  {line}"
    print(line, flush=True)
    LINES.append(line)
    Path("install-results.txt").write_text("\n".join(LINES), "utf-8")


def fail(wrong: str) -> NoReturn:
    tell(f"FAIL: {wrong}")
    raise SystemExit(1)


def check(good: bool, wrong: str) -> None:
    if not good:
        fail(wrong)


def wait_until(what: Callable[[], Any], timeout_s: float, name: str, every_s: float = 1) -> Any:
    end = time.monotonic() + timeout_s
    while time.monotonic() < end:
        if found := what():
            return found
        time.sleep(every_s)
    fail(f"{name} did not come within {timeout_s:.0f} s")


def install(file: Path, log: str) -> None:
    done = subprocess.run([str(file), "/SILENT", "/NORESTART", f"/LOG={log}"], check=False)
    check(done.returncode == 0, f"{file.name} ended with {done.returncode}")


def jarvis(*args: str, timeout_s: float = 120) -> str:
    env = {**os.environ, "PYTHONUTF8": "1"}
    done = subprocess.run(
        [str(PYTHON), "-m", "jarvis", *args],
        cwd=APP, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=timeout_s, env=env, check=False,
    )  # fmt: skip
    return done.stdout + done.stderr


def address() -> dict[str, Any] | None:
    try:
        found: dict[str, Any] = json.loads((DATA / "bridge.json").read_text("utf-8"))
        url = f"http://127.0.0.1:{found['port']}/health"
        with urllib.request.urlopen(url, timeout=2) as answer:
            return found | json.load(answer)
    except (OSError, ValueError, urllib.error.URLError):
        return None


class Page:
    """Speaks to the running Jarvis as its own page does, with the Python it was installed with."""

    CODE = """
import asyncio, json, sys
from websockets.asyncio.client import connect
async def main(port, token, messages, wanted, limit):
    async with connect(f"ws://127.0.0.1:{port}/ws?token={token}", max_size=None) as ws:
        for message in json.loads(messages):
            await ws.send(json.dumps(message))
        said = []
        async with asyncio.timeout(float(limit)):
            while True:
                message = json.loads(await ws.recv())
                if message["type"] == "assistant_message":
                    said.append(message["text"])
                if message["type"] in json.loads(wanted):
                    print(json.dumps({**message, "said": " ".join(said)})); return
asyncio.run(main(*sys.argv[1:]))
"""

    @classmethod
    def ask(
        cls, messages: list[dict[str, Any]], wanted: list[str], limit_s: float = 60
    ) -> dict[str, Any]:
        at = address()
        if at is None:
            fail("Jarvis does not answer")
        done = subprocess.run(
            [str(PYTHON), "-c", cls.CODE, str(at["port"]), at["token"], json.dumps(messages),
             json.dumps(wanted), str(limit_s)],
            capture_output=True, text=True, encoding="utf-8", check=False,
            env={**os.environ, "PYTHONUTF8": "1"},
        )  # fmt: skip
        if done.returncode:
            fail(f"no {wanted}: {done.stderr[-300:]}")
        answer: dict[str, Any] = json.loads(done.stdout)
        return answer

    @classmethod
    def state(cls) -> dict[str, Any]:
        return cls.ask([{"type": "setup"}], ["setup"])

    @classmethod
    def say(cls, text: str, limit_s: float) -> tuple[str, str, float]:
        """(what it said, how the turn ended, seconds)"""
        began = time.monotonic()
        turn = cls.ask([{"type": "command", "text": text}], ["turn_finished"], limit_s)
        return str(turn["said"]), str(turn["status"]), time.monotonic() - began


def why_no_model() -> str:
    """The model server itself, asked the same way, and what Jarvis wrote down."""
    found = []
    config = APP / "config" / "machine.toml"
    found.append(config.read_text("utf-8")[-120:] if config.exists() else "no machine.toml")
    for path, body in (
        ("api/tags", None),
        ("v1/chat/completions", {
            "model": "jarvis-llama3.2", "max_tokens": 5,
            "messages": [{"role": "user", "content": "Say hi."}],
        }),
    ):  # fmt: skip
        request = urllib.request.Request(
            f"http://127.0.0.1:11434/{path}",
            json.dumps(body).encode() if body else None,
            {"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=300) as answer:
                found.append(f"{path}: {answer.read().decode()[:500]}")
        except urllib.error.HTTPError as exc:
            found.append(f"{path}: {exc.code} {exc.read().decode()[:500]}")
        except OSError as exc:
            found.append(f"{path}: {exc}")
    log = (DATA / "logs" / "jarvis.log").read_text("utf-8", errors="replace").splitlines()
    found += [line for line in log if " WARNING " in line or " ERROR " in line][-8:]
    return "\n".join(found)


# What is asked, and what a right answer has in it. The first one once got "the user didn't answer
# the question" after two minutes, and passed, because nobody looked at what it said.
ANSWERS = (
    ("why is the sky blue, in one sentence", r"scatter|sunlight|atmosphere"),
    ("tell me a joke", r"^(?!.*(?:tool|call)).{20,}"),
)


def first_start(model: str) -> None:
    at = wait_until(address, 180, "the installed Jarvis")
    tell(f"pass: Jarvis {at['version']} runs, started by the installer")
    state = Page.state()
    check(state["needed"] and not state["steps"], f"it did not ask first: {state}")
    names = [(one["id"], round(one["bytes"] / 1e9, 1)) for one in state["models"]]
    tell(f"pass: it asks first: {state['pc']}, offers {names}")
    Page.ask([{"type": "setup", "start": model}], ["setup"])
    wait_until(lambda: Page.state()["speech"], 900, "the speech models", 3)
    tell("pass: it can hear and speak")
    reply, _, took = Page.say("what time is it", 60)
    check(":" in reply, f"no time in {reply!r}")
    tell(f"pass: it told the time in {took:.1f} s, before there is a language model")
    reply, status, _ = Page.say("why is the sky blue", 60)
    check("still on its way" in reply, f"it does not say what is missing: {status} {reply!r}")
    tell(f"pass: asked for more than that, it says: {reply}")

    def finished() -> dict[str, Any] | None:
        now = Page.state()
        return None if now["running"] else now

    state = wait_until(finished, 2400, "the language model", 5)
    steps = {step["id"]: step["state"] for step in state["steps"]}
    check(set(steps.values()) == {"done"}, f"not everything arrived: {state['steps']}")
    tell(f"pass: everything is there: {steps}")
    for question, right in ANSWERS:
        reply, status, took = Page.say(question, 600)
        if status != "ok" or not re.search(right, reply, re.I):
            check(False, f"no answer: {status} {reply!r}\n{why_no_model()}")
        tell(f"pass: the language model answers after {took:.0f} s: {reply}")


def own_files() -> None:
    """What it runs on came with it."""
    code = (
        "import ctypes, sys, onnxruntime, ctranslate2; k = ctypes.windll.kernel32; "
        "k.GetModuleHandleW.restype = ctypes.c_void_p; b = ctypes.create_unicode_buffer(300); "
        "k.GetModuleFileNameW(ctypes.c_void_p(k.GetModuleHandleW('msvcp140.dll')), b, 300); "
        "print(sys.base_prefix); print(b.value)"
    )
    done = subprocess.run([str(PYTHON), "-c", code], capture_output=True, text=True, check=False)
    lines = done.stdout.splitlines()
    check(len(lines) == 2, f"the packages do not load: {done.stderr[-400:]}")
    inside = [str(APP).casefold() in line.casefold() for line in lines]
    check(all(inside), f"it uses something of this machine: {lines}")
    tell("pass: Python and the C++ runtime are its own")


def update(file: Path) -> None:
    before = address()
    check(before is not None, "nothing runs before the update")
    assert before is not None
    (APP / "config" / "local.toml").write_text("[voice]\nfirst_minute = false\n", "utf-8")
    began = time.monotonic()
    install(file, "update.log")

    def new() -> dict[str, Any] | None:
        now = address()
        return now if now and now["pid"] != before["pid"] else None

    wait_until(new, 180, "the new Jarvis")
    check((APP / "config" / "local.toml").exists(), "the settings are gone")
    check(not Page.state()["needed"], "it asks for the models again")
    tell(
        f"pass: updated while it ran, in {time.monotonic() - began:.0f} s, settings and models kept"
    )


def remove() -> None:
    (uninstaller,) = APP.glob("unins*.exe")
    subprocess.run([str(uninstaller), "/VERYSILENT", "/NORESTART"], check=True)
    wait_until(lambda: not (APP / ".venv").exists() and address() is None, 120, "the removal")
    gone = time.monotonic() + 30  # the uninstaller deletes itself last, after it has ended
    while uninstaller.exists() and time.monotonic() < gone:
        time.sleep(1)
    left = [str(p.relative_to(APP)) for p in APP.rglob("*") if p.is_file()] if APP.exists() else []
    check(left == ["config\\local.toml"], f"left behind: {left[:10]}")
    check((DATA / "jarvis.db").exists(), "it deleted what it remembers without asking")
    check(not (STARTUP / "Jarvis.lnk").exists(), "it would still start with Windows")
    tell("pass: removed; only your settings and what it remembers stay")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("file", type=Path)
    parser.add_argument("--newer", type=Path)
    parser.add_argument("--model", default="small")
    args = parser.parse_args()
    if os.environ.get("GITHUB_ACTIONS") != "true":
        sys.exit("This installs, updates, and removes Jarvis. It runs on GitHub's machines only.")
    tell(f"{args.file.name}: {args.file.stat().st_size / 1e6:.0f} MB")
    install(args.file, "install.log")
    check((STARTUP / "Jarvis.lnk").exists(), "it does not start with Windows")
    tell("pass: installed")
    own_files()
    first_start(args.model)
    if args.newer:
        update(args.newer)
    check("has left" in jarvis("quit"), "jarvis quit")
    tell("pass: jarvis quit")
    remove()


if __name__ == "__main__":
    main()
