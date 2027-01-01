"""Reads tests/fixtures/meant.yaml: what was said, what came before, and what it means."""

from __future__ import annotations

import json
import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from jarvis.core.moment import Moment


def read(name: str) -> dict[str, Any]:
    text = (Path(__file__).parent / "fixtures" / f"{name}.yaml").read_text(encoding="utf-8")
    found = yaml.safe_load(text)
    assert isinstance(found, dict)
    return found


DATA = read("meant")
WINDOWS: dict[str, tuple[str, str]] = {name: tuple(w) for name, w in DATA["windows"].items()}
BEFORE: dict[str, dict[str, Any]] = DATA["before"]
APPS = (
    "Notepad", "Visual Studio Code", "Spotify", "Calculator", "Google Chrome", "Brave", "Word",
    "Settings",
)  # fmt: skip


@dataclass(frozen=True)
class Want:
    tool: str
    args: dict[str, str] = field(default_factory=dict)

    def fits(self, tool: str, args: dict[str, Any]) -> bool:
        return tool == self.tool and all(
            _plain(args.get(name)) == _plain(value) for name, value in self.args.items()
        )


@dataclass(frozen=True)
class Said:
    text: str
    wanted: str  # as it stands in the file
    front: str | None = None
    before: str | None = None
    standing: tuple[str, ...] = ()

    @property
    def step(self) -> int | None:
        """The later step of the plan this waits for, or None."""
        match = re.match(r"later (\d)", self.wanted)
        return int(match[1]) if match else None

    @property
    def tools(self) -> set[str]:
        """What the model may choose, when no rule is expected."""
        match = re.match(r"(?:model|later \d:) (.+)", self.wanted)
        return set(match[1].split("|")) if match else set()

    @property
    def calls(self) -> list[Want]:
        return [want(part) for part in self.wanted.split(" + ")]

    @property
    def name(self) -> str:
        return f"{self.before or 'nothing'} / {self.front or 'no window'} / {self.text}"


def want(written: str) -> Want:
    """A call as it stands in the lists: `set_timer seconds=300`."""
    tool, *rest = shlex.split(written)
    return Want(tool, dict(item.split("=", 1) for item in rest))


def _plain(value: Any) -> str:
    if isinstance(value, bool):
        return str(value).casefold()
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).casefold()


def load(*names: str) -> list[Said]:
    """The sentences of these lists; all of them use the "before" and "windows" of meant.yaml."""
    return [
        Said(
            str(text),
            str(wanted),
            group.get("front"),
            group.get("before"),
            tuple(group.get("standing", ())),
        )
        for name in names or ("meant",)
        for group in read(name)["groups"]
        for text, wanted in group["say"].items()
    ]


def as_args(arguments: str) -> dict[str, Any]:
    found = json.loads(arguments or "{}")
    assert isinstance(found, dict)
    return found


def note(moment: Moment, before: str) -> None:
    """Bring Jarvis into the state "before" describes, as the agent would have noted it."""
    state = BEFORE[before]
    for call in state["calls"]:
        if not call.get("running"):
            moment.add(
                state["said"], call["tool"], dict(call["args"]), call.get("data"), call.get("error")
            )
    if state.get("stopped"):
        running = next(call for call in state["calls"] if call.get("running"))
        moment.stop(state["said"], (running["tool"], dict(running["args"])), more=False)


def history(before: str) -> list[dict[str, Any]]:
    """The same as the model remembers it: the request, the calls, and what they answered."""
    state = BEFORE[before]
    messages: list[dict[str, Any]] = [{"role": "user", "content": state["said"]}]
    for number, call in enumerate(state["calls"]):
        if call.get("running"):
            continue
        name, arguments = call["tool"], json.dumps(call["args"])
        made = {"id": f"before_{number}", "type": "function"}
        messages += [
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [{**made, "function": {"name": name, "arguments": arguments}}],
            },
            {
                "role": "tool",
                "tool_call_id": made["id"],
                "content": json.dumps(
                    {"ok": False, "error": call["error"]}
                    if call.get("error")
                    else {"ok": True, "data": call.get("data")}
                ),
            },
        ]
    messages.append(
        {"role": "assistant", "content": "Stopped." if state.get("stopped") else "Done."}
    )
    return messages
