"""What the rules leave to the real local model: which tool does it choose first? (ADR-151)

    uv run pytest -m llm tests/e2e/test_meant.py

The sentences, what came before, and the window in front are those of tests/fixtures/meant*.yaml.
Only the model's first choice is looked at. No tool that it chooses runs. MEANT_PART=2/4 takes every
fourth sentence, for several machines, and MEANT_OUT names a file for the results.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from jarvis.config import load_settings
from jarvis.core.pipeline import FAST_STAGES, RouteRequest, route
from jarvis.core.semantic_routing import SemanticRouter
from jarvis.llm.client import LLMClient
from jarvis.llm.types import LLMReply, ToolCall
from tests.conftest import FakeDesktop, MakeApp, fake_apps
from tests.meant import APPS, WINDOWS, Said, as_args, history, load, note

pytestmark = pytest.mark.llm
PATIENCE_S = 900  # a machine without a GPU is slow, and this is about what it chooses
NUMBER, OF = (int(n) for n in os.environ.get("MEANT_PART", "1/1").split("/"))
LIST = [
    said
    for said in load("meant", "meant_new", "meant_unseen")
    if said.step is None and said.wanted != "stop"
]


class FirstChoice:
    """The real model, asked once. The agent hears "Okay." and has nothing to run."""

    def __init__(self, client: Any) -> None:
        self._client = client
        self.reply: LLMReply | None = None

    @property
    def model(self) -> str:
        return str(self._client.model)

    async def complete(self, *args: Any, **options: Any) -> LLMReply:
        if self.reply is None:
            self.reply = await self._client.complete(*args, **options)
        return replace(self.reply, text="Okay.", tool_calls=[])

    async def check(self) -> str | None:
        return None

    async def aclose(self) -> None:
        await self._client.aclose()


def fits(said: Said, call: ToolCall | None, text: str) -> bool:
    if said.wanted == "ask":
        return (call is not None and call.name == "ask_user") or (call is None and "?" in text)
    if call is None:  # where nothing was asked for, words are as good as a question
        return "ask_user" in said.tools and text.strip(" .") not in ("", "Done")
    if said.tools:
        return call.name in said.tools
    try:
        return said.calls[0].fits(call.name, as_args(call.arguments))
    except (json.JSONDecodeError, AssertionError):
        return False


@pytest.fixture(scope="module")
def results() -> Iterator[list[tuple[bool, str]]]:
    found: list[tuple[bool, str]] = []
    yield found
    right = sum(ok for ok, _ in found)
    lines = [f"{right} of {len(found)} right", *(line for ok, line in found if not ok)]
    print("\n" + "\n".join(lines))
    if os.environ.get("MEANT_OUT"):
        out = Path(os.environ["MEANT_OUT"])
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("\n".join(lines) + "\n", encoding="utf-8")


@pytest.mark.parametrize("said", LIST[NUMBER - 1 :: OF], ids=lambda said: said.name)
async def test_the_model_knows_what_you_mean(
    said: Said,
    make_app: MakeApp,
    desktop: FakeDesktop,
    results: list[tuple[bool, str]],
    tmp_path: Path,
) -> None:
    model = FirstChoice(client(tmp_path))
    h = make_app(llm=model, overrides={"agent": {"turn_timeout_s": PATIENCE_S}})
    h.app.services.semantic = SemanticRouter(
        h.app.settings.agent, h.app.settings.llm.providers["local"].base_url, tmp_path / "cache"
    )
    cfg = h.app.settings.apps
    h.app.services.apps = fake_apps(
        *APPS, aliases=cfg.aliases, process_names=cfg.process_names, sounds_like=cfg.sounds_like
    )
    h.app.services.contacts.add("Amma", "+910000000001", ["mom"])
    h.app.services.contacts.add("Ravi Kumar", "+910000000002", ["ravi"])
    for fact in said.standing:
        h.app.services.memory.add(fact, "standing")
    if said.front:
        desktop.foreground = desktop.add(*WINDOWS[said.front]).hwnd
    if said.before:
        note(h.app.agent.moment, said.before)
        h.app.agent.conversation.extend(history(said.before))
    request = RouteRequest(said.text, h.app.registry, h.app.services, moment=h.app.agent.moment)
    ruled, _ = await route(request, FAST_STAGES, 60_000)
    if ruled is not None and not (ruled.meant is not None and ruled.meant.request):
        pytest.skip("a rule knows it (tests/unit/test_meant.py)")
    await h.app.agent.run_turn(said.text)
    await model.aclose()
    if model.reply is None:
        results.append((False, f"{said.name}: NO ANSWER from the model"))
        pytest.fail("the model did not answer")
    call = model.reply.tool_calls[0] if model.reply.tool_calls else None
    chosen = f"{call.name} {call.arguments}" if call else f"says {model.reply.text[:80]!r}"
    ok = fits(said, call, model.reply.text)
    results.append((ok, f"{said.name}: {chosen}, wanted {said.wanted}"))
    if not ok:
        pytest.xfail(f"{chosen}, wanted {said.wanted}")  # a score, not a check


def client(folder: Path) -> Any:
    settings = load_settings(overrides={"data_dir": str(folder)})
    local = settings.llm.providers["local"]
    return LLMClient(local.model_copy(update={"timeout_s": PATIENCE_S}))
