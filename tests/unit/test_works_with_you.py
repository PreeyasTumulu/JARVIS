"""Phase 50: what is held for a yes, the steps of a job as they happen, and Undo for all of it."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from jarvis.config import SafetySettings
from jarvis.core.channel import ConfirmationRequest
from jarvis.core.events import AssistantMessage, ConfirmationRequested, StepsChanged
from jarvis.core.steps import MAX_WORDS, in_short, short
from jarvis.platform.uia import Control
from jarvis.server.hub import event_message
from jarvis.tools.base import FINAL, MAY_BE_FINAL, Prepared, Risk, ToolContext, ToolResult
from jarvis.tools.files import moving, selection
from jarvis.tools.policy import HOLD, PolicyGate
from jarvis.tools.registry import tool
from jarvis.tools.ui import guard
from jarvis.tools.ui.keys import parse_keys
from jarvis.voice.channel import VoiceChannel
from jarvis.voice.session import Answer
from tests.conftest import FakeChannel, FakeDesktop, Harness, MakeApp, reply

SAVE = Control("button", "Save")
DELETE = Control("button", "Delete all")
VIEW = Control("button", "View")
PAGE = Control("document", "Text editor")


@tool(risk=Risk.CONFIRM)
async def send(ctx: ToolContext) -> ToolResult:
    """Send something."""
    return ToolResult.success()


class Asked:
    """A voice session that only answers."""

    def __init__(self, answer: str) -> None:
        self.answer, self.heard = answer, list[str]()

    async def listen(self, question: str, **_: Any) -> Answer:
        self.heard.append(question)
        return Answer(self.answer)


class Hands:
    """Yours, which stay off the mouse."""

    def mark(self) -> None:
        return None

    def taken(self) -> bool:
        return False


def finals(h: Harness) -> list[str]:
    return [request.final for request in h.channel.requests]


def steps(h: Harness) -> list[tuple[tuple[str, ...], int]]:
    return [(e.steps, e.at) for e in h.events if isinstance(e, StepsChanged)]


def last_reply(h: Harness) -> AssistantMessage:
    return [e for e in h.events if isinstance(e, AssistantMessage)][-1]


# What has to be held


def test_the_config_can_ask_for_a_hold_but_never_take_one_away() -> None:
    asked = PolicyGate(SafetySettings(hold_to_confirm=["send"]))
    plain = PolicyGate(SafetySettings())
    ordinary = Prepared(args={}, summary="s")
    lost = Prepared(args={}, summary="s", final=FINAL)
    assert plain.evaluate(send, ordinary).final == ""
    assert asked.evaluate(send, ordinary).final == HOLD
    assert plain.evaluate(send, lost).final == asked.evaluate(send, lost).final == FINAL


def test_a_hold_outlives_a_raised_risk() -> None:
    gate = PolicyGate(SafetySettings(tool_risk_overrides={"send": Risk.CONFIRM}))
    assert gate.evaluate(send, Prepared(args={}, summary="s", final=FINAL)).final == FINAL


@pytest.mark.parametrize(
    "label", ["Delete all", "Don't Save", "Buy now", "Uninstall", "Empty Recycle Bin", "Reset"]
)
def test_buttons_that_take_something_for_good_are_held(label: str) -> None:
    rating = guard.target_risk(label)
    assert rating[0] is Risk.CONFIRM
    assert guard.final_words(label, rating) == MAY_BE_FINAL


@pytest.mark.parametrize("label", ["Send", "Sign out", "Close", "Save"])
def test_the_others_stay_one_tap(label: str) -> None:
    assert guard.final_words(label, guard.target_risk(label)) == ""


def test_a_box_that_only_mentions_deleting_is_no_button() -> None:
    assert guard.final_words("Delete after", (Risk.SAFE, None)) == ""


def test_deleting_past_the_recycle_bin_is_final() -> None:
    combos = parse_keys("shift+delete")
    assert guard.keys_risk(combos)[0] is Risk.CONFIRM
    assert guard.keys_final(combos) == FINAL
    assert guard.keys_final(parse_keys("delete, ctrl+s")) == ""


async def test_the_question_carries_it_to_every_screen(
    make_app: MakeApp, desktop: FakeDesktop
) -> None:
    window = desktop.add("Untitled - Notepad", "Notepad")
    desktop.controls[window.hwnd] = [SAVE, DELETE]
    click = ("click", {"app": "notepad", "target": "Delete all"})
    h = make_app([reply("", click), reply("Done.")], channel=FakeChannel(confirm=False))
    await h.app.agent.run_turn("press delete all in notepad")
    assert finals(h) == [MAY_BE_FINAL]
    asked = next(e for e in h.events if isinstance(e, ConfirmationRequested))
    assert event_message(asked)["request"]["final"] == MAY_BE_FINAL
    assert desktop.pressed == []


async def test_forgetting_is_final(make_app: MakeApp) -> None:
    forget = ("forget_history", {"about": "doctor"})
    h = make_app(
        [reply("Try the clinic."), reply("", forget), reply("Done.")],
        channel=FakeChannel(confirm=False),
    )
    await h.app.agent.run_turn("which doctor would you pick for a sore knee")
    await h.app.agent.run_turn("please lose everything about that knee business")
    assert finals(h) == [FINAL]


async def test_by_voice_you_hear_it_before_you_answer() -> None:
    session = Asked("yes")
    channel = VoiceChannel()
    channel.attach(session)  # type: ignore[arg-type]
    request = ConfirmationRequest("r", "forget", "Forget your address", "", None, 30, final=FINAL)
    assert await channel.confirm(request) is True  # said aloud, a yes is enough
    assert await channel.confirm(replace(request, final="")) is True
    assert session.heard == [
        "Should I forget your address? This cannot be undone. Say yes or no.",
        "Should I forget your address? Say yes or no.",
    ]


# The steps of a job


def test_a_step_is_short_and_keeps_secrets_to_itself() -> None:
    assert in_short("open_app", {"name": "Notepad"}) == "Open Notepad"
    assert in_short("set_volume", {"level": 30}) == "Set volume: 30"
    assert in_short("media_pause", {}) == "Media pause"
    assert len(short("word " * 100)) <= MAX_WORDS
    assert "hunter2hunter2" not in short("password: hunter2hunter2")


async def test_a_request_with_several_parts_shows_them_as_steps(
    make_app: MakeApp, desktop: FakeDesktop
) -> None:
    calls = (("set_volume", {"level": 30}), ("set_brightness", {"level": 50}))
    h = make_app([reply("", *calls), reply("Quieter and darker.")])
    await h.app.agent.run_turn("make it a bit cosier in here for reading please")
    told = steps(h)
    assert [at for _, at in told] == [0, 1, 1, 2]
    assert all(len(rows) == 2 for rows, _ in told)
    assert told[-1][0][0].endswith("30")


async def test_one_tool_is_no_list(make_app: MakeApp, desktop: FakeDesktop) -> None:
    h = make_app()
    await h.app.agent.run_turn("set the volume to 60")
    assert [rows for rows, _ in steps(h) if rows] == []


async def test_all_done_is_not_said_when_a_step_failed(
    make_app: MakeApp, desktop: FakeDesktop
) -> None:
    calls = (
        ("set_volume", {"level": 30}),
        ("focus_app", {"name": "an app that is not there"}),
        ("set_brightness", {"level": 50}),
    )
    h = make_app([reply("", *calls), reply("Only the app is missing.")])
    await h.app.agent.run_turn("make it a bit cosier in here for reading please")
    assert ((), 0) in steps(h)
    assert steps(h)[-1] == ((), 0)
    assert not last_reply(h).can_undo


async def test_looking_things_up_is_not_a_job(make_app: MakeApp) -> None:
    calls = (("list_reminders", {}), ("clipboard_history", {}))
    h = make_app([reply("", *calls), reply("Nothing much.")])
    await h.app.agent.run_turn("anything I should know about before I go")
    assert steps(h)[-1] == ((), 0)
    assert not last_reply(h).can_undo


async def test_the_task_runner_tells_its_steps(
    make_app: MakeApp, desktop: FakeDesktop, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("jarvis.platform.takeover.Takeover", Hands)
    window = desktop.add("Untitled - Paint", "mspaint")
    desktop.controls[window.hwnd] = [Control("document", "Text editor"), SAVE]
    desktop.lines[window.hwnd] = ["Canvas"]
    work = ("operate_app", {"app": "paint", "task": "write hello and save it"})
    plan = {
        "steps": [
            {"do": "type", "text": "hello"},
            {"do": "keys", "keys": "ctrl+b"},
            {"do": "click", "target": "Save"},
        ]
    }
    h = make_app(
        [reply("", work), reply(json.dumps(plan)), reply("Done.")],
        overrides={"operate": {"settle_s": 0}, "ui": {"ocr_fallback": False}},
    )
    await h.app.agent.run_turn("could you work in paint and write hello and save it")
    rows = ('Type "hello"', "Press ctrl+b", "Click Save")
    told = [item for item in steps(h) if item[0][-1:] == ("Click Save",)]
    assert told[:3] == [(rows, 0), (rows, 1), (rows, 2)]
    assert told[-1] == (rows, 3)


async def test_a_folder_that_is_tidied_up_goes_kind_by_kind(
    make_app: MakeApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, _ = downloads_of(make_app, monkeypatch)
    await h.app.agent.run_turn("tidy up my downloads")
    told = steps(h)
    rows = told[0][0]
    assert sorted(rows) == ["1 into Music", "1 into Pictures", "2 into Documents"]
    assert [at for _, at in told if told][:4] == [0, 1, 2, 3]
    assert last_reply(h).can_undo


async def test_a_mode_says_what_it_does(make_app: MakeApp, desktop: FakeDesktop) -> None:
    modes = {"modes": {"calm": {"volume": 5, "brightness": 30}}}
    h = make_app([reply("", ("start_mode", {"name": "calm"})), reply("On.")], overrides=modes)
    await h.app.agent.run_turn("start calm mode")
    rows = ("Set the volume to 5", "Set the brightness to 30")
    assert [item for item in steps(h) if item[0] == rows] == [(rows, 0), (rows, 1), (rows, 2)]


# Undo


def downloads_of(make_app: MakeApp, monkeypatch: pytest.MonkeyPatch) -> tuple[Harness, Path]:
    h = make_app([reply("The model.")] * 4)
    downloads = h.files_root / "Downloads"
    downloads.mkdir()
    for name in ("a.pdf", "b.pdf", "cat.jpg", "song.mp3"):
        (downloads / name).write_bytes(b"1")
    monkeypatch.setattr(moving, "known_place", lambda guard, spoken: downloads)
    monkeypatch.setattr(selection, "explorer_windows", dict)
    return h, downloads


async def test_undo_takes_back_all_of_the_request(make_app: MakeApp, desktop: FakeDesktop) -> None:
    desktop.volume, desktop.brightness = 40, 70
    calls = (("set_volume", {"level": 30}), ("set_brightness", {"change": -20}))
    h = make_app([reply("", *calls), reply("Quieter and darker.")])
    await h.app.agent.run_turn("make it a bit cosier in here for reading please")
    assert (desktop.volume, desktop.brightness) == (30, 50)
    answer = last_reply(h)
    assert answer.can_undo
    result = await h.app.agent.undo_turn(answer.turn_id)
    assert result is not None
    assert (desktop.volume, desktop.brightness) == (40, 70)


async def test_undo_belongs_to_the_last_request(make_app: MakeApp, desktop: FakeDesktop) -> None:
    desktop.volume, desktop.brightness = 40, 70
    calls = (("set_volume", {"level": 30}), ("set_brightness", {"change": -20}))
    h = make_app([reply("", *calls), reply("Quieter and darker.")])
    await h.app.agent.run_turn("make it a bit cosier in here for reading please")
    old = last_reply(h).turn_id
    await h.app.agent.run_turn("what time is it")
    assert await h.app.agent.undo_turn(old) is None  # pressed too late: nothing happens
    assert await h.app.agent.undo_turn("another") is None
    assert (desktop.volume, desktop.brightness) == (30, 50)


async def test_undo_of_a_level_and_mute_in_one_call(
    make_app: MakeApp, desktop: FakeDesktop
) -> None:
    call = ("set_volume", {"level": 30, "mute": True})
    h = make_app([reply("", call), reply("Muted, at 30 percent.")])
    await h.app.agent.run_turn("set the volume to 30 and mute it")
    assert (desktop.volume, desktop.muted) == (30, True)
    await h.app.agent.run_turn("undo that")
    assert (desktop.volume, desktop.muted) == (40, False)


async def test_no_button_when_a_part_cannot_be_taken_back(
    make_app: MakeApp, desktop: FakeDesktop
) -> None:
    calls = (("set_volume", {"level": 30}), ("set_brightness", {"level": 50}))  # it was not read
    h = make_app([reply("", *calls), reply("Quieter and darker.")])
    await h.app.agent.run_turn("make it a bit cosier in here for reading please")
    assert steps(h)[-1][1] == 2
    assert not last_reply(h).can_undo


async def test_a_single_small_change_offers_no_button(
    make_app: MakeApp, desktop: FakeDesktop
) -> None:
    h = make_app()
    await h.app.agent.run_turn("set the volume to 60")
    assert not last_reply(h).can_undo


async def test_the_undo_button_puts_the_files_back(
    make_app: MakeApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, downloads = downloads_of(make_app, monkeypatch)
    before = {path.name for path in downloads.iterdir()}
    await h.app.agent.run_turn("tidy up my downloads")
    assert {path.name for path in downloads.iterdir()} != before
    await h.app.agent.undo_turn(last_reply(h).turn_id)
    assert {path.name for path in downloads.iterdir()} == before


# The orb out of the notch, as the tools send it


class Orb:
    """Where the notch's orb was sent, in order."""

    def __init__(self) -> None:
        self.did: list[tuple[object, ...]] = []
        self.on_the_way = lambda: None  # what you do while it flies

    async def point(self, x: int, y: int) -> None:
        self.did.append(("to", x, y))
        self.on_the_way()

    def tap(self) -> None:
        self.did.append(("tap",))

    def ride(self, x: int, seconds: float) -> None:
        self.did.append(("ride", x))


def with_orb(
    make_app: MakeApp,
    desktop: FakeDesktop,
    call: tuple[str, dict[str, object]],
    *controls: Control,
) -> tuple[Harness, Orb]:
    window = desktop.add("Notes - Notepad", "notepad")
    desktop.foreground = window.hwnd
    desktop.controls[window.hwnd] = list(controls)
    h = make_app([reply("", call), reply("Done.")])  # Notepad does not ask
    orb = Orb()
    h.app.services.pointer = orb
    return h, orb


async def test_the_orb_is_there_before_the_click(make_app: MakeApp, desktop: FakeDesktop) -> None:
    h, orb = with_orb(make_app, desktop, ("click", {"app": "notepad", "target": "View"}), VIEW)
    await h.app.agent.run_turn("would you kindly open the view thing over there")
    assert orb.did == [("to", 50, 10), ("tap",)]
    assert desktop.pressed == ["View"]


async def test_the_orb_goes_along_with_what_is_dragged(
    make_app: MakeApp, desktop: FakeDesktop
) -> None:
    call = ("drag", {"app": "notepad", "source": "Eggs", "target": "Done"})
    h, orb = with_orb(
        make_app, desktop, call, Control("list item", "Eggs"), Control("list", "Done")
    )
    await h.app.agent.run_turn("would you kindly put those eggs where they belong")
    assert orb.did == [("to", 50, 10), ("to", 50, 30)]
    assert desktop.drags == [((50, 10), (50, 30))]


async def test_the_orb_rides_along_with_what_is_typed(
    make_app: MakeApp, desktop: FakeDesktop, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("jarvis.platform.uia.typing_area", lambda _hwnd: (100, 50, 400, 70))
    h, orb = with_orb(make_app, desktop, ("type_text", {"app": "notepad", "text": "hello"}), PAGE)
    await h.app.agent.run_turn("would you kindly put hello into my notes")
    assert orb.did == [("to", 122, 60), ("ride", 162)]  # five letters of 8 pixels, and its lead
    assert desktop.typed == ["hello"]


async def test_the_orb_never_leaves_the_box(
    make_app: MakeApp, desktop: FakeDesktop, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("jarvis.platform.uia.typing_area", lambda _hwnd: (100, 50, 400, 70))
    call = ("type_text", {"app": "notepad", "text": "hello there " * 9})
    h, orb = with_orb(make_app, desktop, call, PAGE)
    await h.app.agent.run_turn("would you kindly put that into my notes")
    assert orb.did[-1] == ("ride", 422)


async def test_an_app_that_does_not_say_where_its_text_goes(
    make_app: MakeApp, desktop: FakeDesktop, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("jarvis.platform.uia.typing_area", lambda _hwnd: None)
    h, orb = with_orb(make_app, desktop, ("type_text", {"app": "notepad", "text": "hello"}), PAGE)
    await h.app.agent.run_turn("would you kindly put hello into my notes")
    assert orb.did == []
    assert desktop.typed == ["hello"]


async def test_nothing_is_typed_into_a_password_box_you_clicked_meanwhile(
    make_app: MakeApp, desktop: FakeDesktop, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The flight takes up to half a second, and the look before it is too old by then."""
    monkeypatch.setattr("jarvis.platform.uia.typing_area", lambda _hwnd: (100, 50, 400, 70))
    h, orb = with_orb(make_app, desktop, ("type_text", {"app": "notepad", "text": "hello"}), PAGE)

    def click_the_password() -> None:
        desktop.field[desktop.foreground] = Control("field", "Password", password=True)

    orb.on_the_way = click_the_password
    await h.app.agent.run_turn("would you kindly put hello into my notes")
    assert desktop.typed == []
    assert ("ride", 162) not in orb.did
