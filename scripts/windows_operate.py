"""Let the real local model work in a real app, through the real `operate_app`, and look at what
came of it. Opens Notepad on this desktop, so leave the mouse alone while it runs (moving it stops
Jarvis, which is the point).

Usage:
    uv run python scripts/windows_operate.py --out results/operate.md
"""

from __future__ import annotations

import argparse
import asyncio
import ctypes
import json
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from jarvis.app import App, build_app
from jarvis.config import load_settings
from jarvis.core.channel import ConfirmationRequest
from jarvis.llm.types import ToolCall
from jarvis.platform import sendinput
from jarvis.storage.repositories import utc_now
from jarvis.tools.base import ToolContext
from jarvis.tools.ui.operate import look

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from windows_check import Notepad  # noqa: E402

user32 = ctypes.windll.user32
GWL_STYLE, WS_HSCROLL = -16, 0x00100000


class SaysYes:
    """The person at the PC, who agreed to this task and to what is named here."""

    name = "check"

    def __init__(self, *also: str) -> None:
        self.also = also
        self.asked: list[str] = []

    async def confirm(self, request: ConfirmationRequest) -> bool:
        self.asked.append(request.summary)
        return len(self.asked) == 1 or any(name in request.summary for name in self.also)

    async def ask(self, question: str, options: Sequence[str] | None = None) -> str:
        self.asked.append(question)
        return options[0] if options else "yes"


def word_wrap(pad: Notepad) -> bool:
    """Classic Notepad has a horizontal scroll bar only while word wrap is off."""
    edit = user32.FindWindowExW(pad.window, None, "Edit", None)
    return not user32.GetWindowLongW(edit, GWL_STYLE) & WS_HSCROLL


TASKS: list[tuple[str, str, Callable[[Notepad], bool]]] = [
    (
        "write a line",
        "write the words Milk, eggs and bread",
        lambda pad: pad.text.strip().casefold().rstrip(".") == "milk, eggs and bread",
    ),
    ("use a menu", "change the word wrap setting in the Format menu", lambda pad: True),
    (
        "two things",
        "write Dear team, on the first line, and then insert the time and date from the Edit menu",
        lambda pad: (
            pad.text.casefold().count("dear team") == 1 and any(c.isdigit() for c in pad.text)
        ),
    ),
    (
        "a dialog",
        "replace cat with dog everywhere, using Replace in the Edit menu",
        lambda pad: pad.text == "The dog sat. The dog ran.",
    ),
]


def tool_context(app: App, channel: SaysYes) -> ToolContext:
    return ToolContext(
        settings=app.settings,
        channel=channel,
        services=app.services,
        session_id="check",
        turn_id="check",
        handled_by="check",
    )


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("results") / "operate.md")
    args = parser.parse_args()
    if ctypes.windll.shell32.IsUserAnAdmin():
        # On GitHub's machines every program is an administrator, this one too, so Windows lets it
        # control the others. On yours Jarvis is not, and leaves such windows alone.
        sendinput.is_elevated = lambda pid: False
    settings = load_settings(overrides={"operate": {"max_seconds": 600}})
    rows = ["| Task | Result | Steps | Time | What Jarvis did |", "|---|---|---|---|---|"]
    failed, details = 0, [""]  # the steps of what did not work
    for name, task, worked in TASKS:
        channel = SaysYes("Replace")
        app = build_app(settings, channel)
        pad = Notepad()
        wrapped = word_wrap(pad)
        if name == "a dialog":
            pad.write("The cat sat. The cat ran.")
        if name == TASKS[0][0]:
            print(await look(tool_context(app, channel), "notepad"), flush=True)
        began, started = time.perf_counter(), utc_now()
        call = ToolCall("check", "operate_app", json.dumps({"app": "notepad", "task": task}))
        outcome = await app.agent.run_call(call, channel, "check")
        took = time.perf_counter() - began
        await asyncio.sleep(1)
        data = outcome.result.data if isinstance(outcome.result.data, dict) else {}
        good = outcome.result.ok and worked(pad)
        if name == "use a menu":
            good = outcome.result.ok and word_wrap(pad) != wrapped
        failed += not good
        log = "; ".join(data.get("log", [])) or outcome.result.error or ""
        said = outcome.result.speech or ""
        rows.append(
            f"| {task} | {'done' if good else '**not done**'} | {data.get('steps', '')} | "
            f"{took:.0f} s | {log} -> {said} |".replace("\n", " ")
        )
        print(rows[-1], flush=True)
        print("   in Notepad:", repr(pad.text), "asked:", channel.asked, flush=True)
        details.append(
            f"{name}: in Notepad {pad.text!r}, asked {channel.asked}" if not good else ""
        )
        steps = [row for row in app.audit.recent(40) if row["ts"] >= started]
        for step in sorted(steps, key=lambda row: row["id"]):
            line = f"{step['tool']} {step['args_json']} {step['decision']} "
            line += "ok" if step["ok"] else str(step["error"])
            print("   step:", line, (step["result_json"] or "")[:200])
            details.append(f"- {line}" if not good else "")
        pad.close()
        await app.aclose()
        await asyncio.sleep(1)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text("\n".join([*rows, *filter(None, details)]) + "\n", "utf-8")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
