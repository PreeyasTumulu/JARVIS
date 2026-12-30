from __future__ import annotations

import json
import sys

import pytest

from jarvis.core.executor import Decision
from jarvis.core.tool_routing import ALWAYS, GENERAL, look_first, select_tools
from jarvis.tools.catalog import build_registry
from tests.conftest import REPO, FakeChannel, FakeNotificationCenter, MakeApp, reply

REGISTRY = build_registry()


def names(text: str) -> set[str]:
    return {tool.name for tool in select_tools(text, REGISTRY)}


def test_docker_requests_get_docker_tools() -> None:
    chosen = names("stop the postgres container")
    assert {"docker_stop", "docker_list", "ask_user", "speak"} <= chosen
    assert "find_file" not in chosen


def test_file_requests_get_file_tools() -> None:
    chosen = names("what is this file")
    assert {"get_selected_file", "read_file", "find_file"} <= chosen
    assert "docker_stop" not in chosen


@pytest.mark.parametrize(
    "text", ["hi jarvis", "thanks", "thanks, that's all", "tell me a one line joke", "good night!"]
)
def test_small_talk_needs_no_tools(text: str) -> None:
    assert names(text) == set(ALWAYS)


@pytest.mark.parametrize(
    ("text", "tool"),
    [
        ("it's too loud, bring it down", "set_volume"),
        ("find reviews of the RTX 3050 laptop GPU", "web_search"),
        ("is it going to pour in mumbai later", "weather"),
        ("drop my sister a line saying I'm home", "send_whatsapp"),
        ("I want the processor load", "pc_status"),  # only its description says so
        ("blorp zing", "open_app"),
    ],
)
def test_a_request_nothing_recognizes_gets_the_everyday_tools(text: str, tool: str) -> None:
    chosen = names(text)
    assert tool in chosen
    assert len(chosen) <= len(GENERAL) + len(ALWAYS) + 6


def test_every_everyday_tool_exists() -> None:
    assert set(GENERAL) <= set(REGISTRY.names())


def test_the_tools_always_fit_into_what_the_model_can_read() -> None:
    """Hermes reads 8,192 tokens: about 800 are the system prompt, 2,500 the conversation, and it
    needs room for a tool's result and the answer. A character is a little over a quarter token."""
    sys.path.insert(0, str(REPO / "scripts"))
    from benchmark_tools import CASES

    texts = [case.text for case in CASES]
    sizes = {t: len(json.dumps([x.schema() for x in select_tools(t, REGISTRY)])) for t in texts}
    largest = max(sizes, key=lambda text: sizes[text])
    assert sizes[largest] < 11_500, f"{sizes[largest]} characters for {largest!r}"


def test_open_by_name_gets_apps_and_files() -> None:
    chosen = names("open the jarvis readme")
    assert {"open_app", "find_file", "open_file"} <= chosen


@pytest.mark.parametrize(
    "text",
    [
        "message mom that I'll be late",
        "tell Ravi that the meeting moved",
        "send a whatsapp to dad saying hi",
        "let Priya know I reached",
    ],
)
def test_messages_get_send_whatsapp(text: str) -> None:
    assert "send_whatsapp" in names(text)


@pytest.mark.parametrize(
    ("text", "tool"),
    [
        ("my downloads folder is a mess, tidy it up", "sort_files"),
        ("my photos are all over the desktop, group them by month", "sort_files"),
        ("give my resume file the name Resume 2027", "rename_file"),
        ("I want all the PDFs from Downloads in a folder called Bills", "move_files"),
    ],
)
def test_files_are_filed_however_it_is_said(text: str, tool: str) -> None:
    assert tool in names(text)


def test_a_question_about_a_file_moves_nothing() -> None:
    for text in ("give me the name of that file", "what is in the downloads folder"):
        assert "move_files" not in names(text)


@pytest.mark.parametrize(
    "text",
    [
        "type hello world in notepad",
        "click save in notepad",
        "press ctrl s",
        "what does notepad say",
    ],
)
def test_ui_requests_get_ui_tools(text: str) -> None:
    assert {"type_text", "click", "press_keys", "read_window_text"} <= names(text)


def test_working_in_a_website_gets_browser_tools() -> None:
    chosen = names("search for headphones on amazon")
    assert {"browser_open", "browser_type", "browser_click"} <= chosen
    assert "send_whatsapp" not in chosen


async def test_agent_sends_routed_tools(make_app: MakeApp) -> None:
    h = make_app([reply("No containers.")])
    await h.app.agent.run_turn("list my docker containers")
    offered = {t["function"]["name"] for t in h.llm.tools_seen[0] or []}
    assert "docker_list" in offered
    assert "web_search" not in offered


async def test_routing_can_be_turned_off(make_app: MakeApp) -> None:
    h = make_app([reply("ok")], overrides={"agent": {"tool_routing": "all"}})
    await h.app.agent.run_turn("list my docker containers")
    assert len(h.llm.tools_seen[0] or []) == len(REGISTRY)


@pytest.mark.parametrize(
    ("text", "expected", "absent"),
    [
        ("what's reliance trading at", {"market_data"}, {"web_search"}),
        ("bitcoin in rupees", {"crypto_price"}, {"web_search"}),
        ("convert 100 dollars to rupees", {"convert_currency"}, {"web_search"}),
        ("what's the weather tomorrow", {"weather"}, {"web_search"}),
        ("volume to 30", {"set_volume"}, {"weather"}),
        ("lock my laptop", {"lock_screen"}, {"market_data"}),
        ("take a screenshot", {"screenshot"}, {"web_search"}),
        ("remind me in 10 minutes to stretch", {"set_reminder", "set_timer"}, {"web_search"}),
        ("summarize this article https://example.com/a", {"fetch_page"}, set()),
        ("who won the cricket world cup", {"web_search"}, {"open_app"}),
    ],
)
def test_phase4_groups(text: str, expected: set[str], absent: set[str]) -> None:
    chosen = names(text)
    assert expected <= chosen
    assert not absent & chosen


def test_speech_requests_get_only_speak() -> None:
    assert names("announce that the meeting starts in five minutes") == {"speak", "ask_user"}


@pytest.mark.parametrize(
    "text",
    [
        "read my notifications",
        "any new whatsapp messages",
        "anything new from Ravi",
        "what did mom say",
    ],
)
def test_received_messages_get_read_notifications(text: str) -> None:
    assert "read_notifications" in names(text)


def test_sending_a_message_does_not_offer_reading() -> None:
    assert "read_notifications" not in names("message mom that I'll be late")


@pytest.mark.parametrize(
    "text",
    [
        "in notepad, clear everything and write a shopping list",
        "In Paint, resize the canvas to 800 by 600 and then draw a circle",
        "clear everything in notepad and write a shopping list",
        "in windows terminal, delete the temp folder",
    ],
)
def test_several_steps_in_one_app_get_only_operate_app(text: str) -> None:
    assert names(text) == {"operate_app", *ALWAYS}


@pytest.mark.parametrize(
    ("text", "tool"),
    [
        ("in notepad, type hello world", "type_text"),
        ("type salt and pepper in notepad", "type_text"),
        ("in the budget sheet, add a row for rent and set it to 9000", "add_sheet_row"),
        ("in my notes, write buy milk and add eggs", "take_note"),
        ("write down that we change the plan in march and add a test", "take_note"),
        ("in 10 minutes, turn on spotify and set the volume to 30", "schedule_app"),
        ("find the invoice in downloads and open it", "find_file"),
    ],
)
def test_one_step_or_another_tool_keeps_its_tools(text: str, tool: str) -> None:
    assert tool in names(text)


def test_replying_to_an_email_never_offers_whatsapp() -> None:
    chosen = names("reply to Ravi's email saying I'll send the report tonight")
    assert "reply_email" in chosen
    assert "send_whatsapp" not in chosen
    assert "send_whatsapp" in names("reply to Ravi that I'm on my way")


@pytest.mark.parametrize(
    ("text", "parts"),
    [
        (
            "Read my notifications then search the web for what they mention",
            ("read my notifications", "search the web for what they mention"),
        ),
        ("check my inbox, and then reply to it", ("check my inbox", "reply to it")),
        ("open notepad then type hello in it", None),  # nothing to find out first
        ("read my notifications then play some music", None),  # the parts are independent
        ("read my notifications", None),
    ],
)
def test_look_first(text: str, parts: tuple[str, str] | None) -> None:
    assert look_first(text) == parts


async def test_the_second_part_waits_for_what_the_first_finds(
    make_app: MakeApp, notification_center: FakeNotificationCenter
) -> None:
    notification_center.add("WhatsApp", "Ravi", "have you seen the new Pixel phone")
    h = make_app(
        [
            reply("", ("read_notifications", {})),
            reply("Ravi asks about the new Pixel phone."),  # and stops there, as Hermes does
            reply("", ("web_search", {"query": "new Pixel phone"})),
            reply("Okay."),
        ],
        channel=FakeChannel(confirm=False),
    )
    result = await h.app.agent.run_turn(
        "read my notifications then search the web for what they mention"
    )
    seen = [{s["function"]["name"] for s in schemas} for schemas in h.llm.tools_seen]
    assert "read_notifications" in seen[0]
    assert "web_search" not in seen[0]
    assert {"read_notifications", "web_search"} <= seen[1]
    assert "search the web for what they mention" in h.llm.requests[2][-1]["content"]
    # What the message says is private, so searching for it still needs a yes.
    assert [o.decision for o in result.outcomes] == [Decision.AUTO, Decision.DENIED]
    assert not any("only the first part" in str(m["content"]) for m in h.app.agent.conversation)


async def test_a_second_part_already_begun_is_not_asked_for_again(
    make_app: MakeApp, notification_center: FakeNotificationCenter
) -> None:
    notification_center.add("WhatsApp", "Ravi", "have you seen the new Pixel phone")
    h = make_app(
        [
            reply("", ("read_notifications", {})),
            reply("", ("web_search", {"query": "new Pixel phone"})),
            reply("Okay."),
        ],
        channel=FakeChannel(confirm=False),
    )
    await h.app.agent.run_turn("read my notifications then search the web for what they mention")
    assert len(h.llm.requests) == 3
