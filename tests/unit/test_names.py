"""The names around you (ADR-169, ADR-170): how they sound, when Jarvis listens again, when it asks
whom you mean, and what it remembers. Every name here is made up."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from jarvis.cli import main
from jarvis.config import ContactsSettings
from jarvis.core.sounds import alike, latin, ranked, sound
from jarvis.llm.types import ToolCall
from jarvis.platform import whatsapp_ui
from jarvis.platform.whatsapp_ui import Chat
from jarvis.storage.db import Database
from jarvis.tools.base import ToolContext, ToolError
from jarvis.tools.messaging import names as names_module
from jarvis.tools.messaging.contacts import ContactBook
from jarvis.tools.messaging.names import NameBook, _spans, chats_shown, watch_names, who_is_meant
from jarvis.tools.notifications.store import Stored
from jarvis.voice.channel import match_option
from jarvis.voice.phrases import NOBODY
from tests.conftest import FakeChannel, FakeDesktop, Harness, MakeApp

CHATS = ["Karthik", "Lakshmi", "Swathi", "Keerthi", "Uday Kiran", "Family group", "Deepak"]


@pytest.fixture
def contacts() -> ContactBook:
    return ContactBook(Database(":memory:"), ContactsSettings(default_country_code="91"))


@pytest.fixture
def book(contacts: ContactBook) -> NameBook:
    made = NameBook(contacts._db, contacts)
    made.saw(CHATS)
    return made


# How they sound


@pytest.mark.parametrize(
    ("heard", "name"),
    [
        ("Laxmi", "Lakshmi"),
        ("Swati", "Swathi"),
        ("Kartik", "Karthik"),
        ("Dipak", "Deepak"),
        ("Bhavia", "Bhavya"),
        ("Vishal", "Wishal"),
        ("Gautam", "Gowtham"),
        ("Sourabh", "Saurabh"),
        ("Soumya", "Sowmya"),
    ],
)
def test_one_name_in_two_spellings(heard: str, name: str) -> None:
    assert alike(heard, name) >= names_module.SURE


@pytest.mark.parametrize(
    ("heard", "name"),
    [("Ravi", "Rahul"), ("Keerthi", "Karthik"), ("Deepika", "Deepak"), ("Suma", "Uma")],
)
def test_two_names_are_two_names(heard: str, name: str) -> None:
    assert alike(heard, name) < names_module.SURE


def test_a_first_name_is_enough_and_the_whole_name_is_better() -> None:
    assert alike("Uday", "Uday Kiran") >= names_module.SURE
    assert ranked(["Ravi"], ["Ravi Kumar", "Ravi"])[0][1] == "Ravi"


def test_names_in_other_scripts() -> None:
    assert latin("लक्ष्मी") == "Lakshmi"
    assert latin("రవి") == "Ravi"
    assert latin("José") == "Jose"
    assert sound("కార్తీక్") == sound("Kartik")
    assert latin("Ravi 🙂") == "Ravi"
    assert alike("", "Ravi") == 0
    assert ranked(["  "], ["Ravi"]) == [(0.0, "Ravi")]


def test_the_first_sound_has_to_be_the_same(contacts: ContactBook) -> None:
    book = NameBook(contacts._db, contacts)
    book.saw(["Ashwini", "Yashwanth"])
    assert book.surely("Yashwin") is None  # by its letters it is nearer to Ashwini
    assert set(book.candidates("Yashwin", book.all())) == {"Ashwini", "Yashwanth"}


# Where a name may be


@pytest.mark.parametrize(
    ("text", "who"),
    [
        ("open the chat with Cartique", "Cartique"),
        ("Open Cartique's chat on WhatsApp.", "Cartique"),
        (" Open Cartique's chat on WhatsApp.", "Cartique"),  # Whisper begins with a space
        (" No, Karthik.", "Karthik"),
        ("open Uday Kiran on whatsapp", "Uday Kiran"),
        ("tell Ravi I'm late", "Ravi"),
        ("send hi to Karthik", "Karthik"),
        ("call Amma", "Amma"),
        ("did Swathi reply?", "Swathi"),
        ("what did Swathi say", "Swathi"),
        ("any new email from Pooja Iyer?", "Pooja Iyer"),
        ("no, I meant Karthik", "Karthik"),
    ],
)
def test_where_a_person_is_named(text: str, who: str) -> None:
    assert who in [text[a:b] for a, b in _spans(text)]


@pytest.mark.parametrize(
    "text",
    [
        "open notepad",
        "tell me a joke",
        "tell Claude to fix the bug",
        "search youtube for lofi music",
        "set a timer for ten minutes",
        "open this chat",
        "send it",
        "what is the weather in Hyderabad",
        "turn the volume down",
    ],
)
def test_most_commands_name_nobody(book: NameBook, text: str) -> None:
    assert _spans(text) == []
    assert book.settle(text) == (text, [])  # no second listen, so no time lost


# Listening twice


def test_a_known_name_is_not_listened_for_again(book: NameBook) -> None:
    for text in ("open the chat with Karthik", "message uday I'm late"):
        assert book.settle(text) == (text, [])


def test_a_near_name_is_listened_for_again(book: NameBook) -> None:
    text, near = book.settle("open the chat with Cartique")
    assert text == "open the chat with Cartique"
    assert near[0] == "Karthik"
    assert len(near) <= names_module.NEAREST


def test_both_listens_have_to_agree(book: NameBook) -> None:
    agreed = book.decide("open the chat with Kartik.", "open the chat with Karthik")
    assert agreed == "open the chat with Karthik."
    # Nothing like it was heard the first time: it is only a guess, and a question.
    first = "open the chat with Cartique"
    assert book.decide(first, "open the chat with Karthik") == first
    assert book.guess("cartique") == "Karthik"
    assert book.surely("Cartique") is None
    assert book.candidates("Cartique", CHATS)[0] == "Karthik"


def test_a_second_listen_without_a_name_changes_nothing(book: NameBook) -> None:
    first = "open the chat with Kartik"
    assert book.decide(first, "open the chat") == first
    assert book.decide("open notepad", "open the chat with Karthik") == "open notepad"


def test_two_with_the_same_first_name_are_asked_about(book: NameBook) -> None:
    book.saw(["Ravi Kumar", "Ravi Teja"])
    assert book.decide("message Ravy", "message Ravi") == "message Ravi"
    assert book.surely("Ravi") is None
    assert set(book.candidates("Ravi", book.all())) == {"Ravi Kumar", "Ravi Teja"}


def test_an_empty_book_costs_nothing(contacts: ContactBook) -> None:
    empty = NameBook(contacts._db, contacts)
    assert empty.settle("open the chat with Ravi") == ("open the chat with Ravi", [])
    assert empty.likely() == []


# What is kept


def test_contacts_and_chats_are_one_list(contacts: ContactBook, book: NameBook) -> None:
    contacts.add("Amma", "+91 90000 00001", ["Mom"])
    contacts.add("karthik", "+91 90000 00002")
    assert "Amma" in book.all()
    assert [n for n in book.all() if n.casefold() == "karthik"] == ["Karthik"]
    assert book.settle("call mom") == ("call mom", [])  # a nickname is a name


def test_numbers_and_noise_are_no_names(book: NameBook) -> None:
    book.saw(["+91 98765 43210", "🙂", "", "x" * 80])
    assert len(book.all()) == len(CHATS)


def test_who_you_write_to_comes_first(book: NameBook) -> None:
    book.used("Swathi")
    assert book.likely()[0] == "Swathi"
    with book.expecting(["Deepak"]):
        assert book.likely()[0] == "Deepak"
    assert book.likely()[0] == "Swathi"


def test_only_so_many_are_kept(book: NameBook, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(names_module, "MAX_NAMES", 3)
    book.used("Swathi")
    book.saw(["Priya"])
    assert len(book.all()) == 3
    assert {"Swathi", "Priya"} <= set(book.all())


def test_a_mishearing_is_learned_and_forgotten(book: NameBook) -> None:
    book.learn("Cartique", "Karthik")
    assert book.settle("open the chat with cartique.") == ("open the chat with Karthik.", [])
    assert book.surely("Cartique") == "Karthik"
    assert book.surely("Cartique", ["Lakshmi"]) is None  # not one of those asked about
    assert book.forget("cartique") == 1
    assert book.learned() == {}
    book.learn("Cartique", "Karthik")
    assert book.forget("Karthik") == 2  # the name, and what was learned for it
    book.forget_all()
    assert book.all() == []


def test_a_real_name_never_becomes_somebody_else(book: NameBook) -> None:
    book.learn("Lakshmi", "Karthik")
    book.learn("uday", "Karthik")
    book.learn("him", "Karthik")
    book.learn("Karthik", "Karthik")
    assert book.learned() == {}


def test_which_of_two_ravis_is_remembered(book: NameBook) -> None:
    book.saw(["Ravi Kumar", "Ravi Teja"])
    assert book.candidates("Ravi", book.all()) == ["Ravi Kumar", "Ravi Teja"]  # the latest first
    book.learn("Ravi", "Ravi Teja")
    assert book.surely("Ravi", book.all()) == "Ravi Teja"
    assert book.surely("Ravi Kumar", book.all()) == "Ravi Kumar"
    book.learn("Ravi", "Ravi Kumar")  # "no, I meant Ravi Kumar"
    assert book.surely("Ravi", book.all()) == "Ravi Kumar"


@pytest.mark.parametrize(("heard", "name"), [("Mon", "Mohan"), ("Hrithik", "Ritika Das")])
def test_one_sound_more_in_a_short_name_is_somebody_else(
    book: NameBook, heard: str, name: str
) -> None:
    book.saw([name])
    assert book.surely(heard, book.all()) is None
    assert book.decide(f"call {heard}", f"call {name}") == f"call {heard}"


def test_a_short_name_that_sounds_the_same_needs_no_question(book: NameBook) -> None:
    book.saw(["Ravi Kumar", "Geetha"])
    assert book.surely("Ravee", book.all()) == "Ravi Kumar"
    assert book.surely("Gita", book.all()) == "Geetha"


def test_a_name_from_the_hint_is_known_as_such(book: NameBook) -> None:
    book.saw(["Aishwarya Rao", "Karthik"])
    assert book.hinted("open Aishwarya's chat") == "Aishwarya"
    assert book.hinted("call Karthik") == "Karthik"
    assert book.hinted("open notepad") == ""
    assert book.hinted("call Abhishek") == ""
    assert book.said("call Kartique", "Karthik")
    assert not book.said("open Abhishek's chat", "Aishwarya")


def test_learning_can_be_switched_off(contacts: ContactBook) -> None:
    contacts.add("Amma", "+91 90000 00001")
    shut = NameBook(contacts._db, contacts, keep=False)
    shut.saw(["Karthik"])
    shut.used("Karthik")
    shut.learn("Cartique", "Karthik")
    assert shut.all() == ["Amma"]
    assert shut.learned() == {}


def test_a_sentence_with_a_name_stays_on_this_pc(book: NameBook) -> None:
    assert book.named_in("explain step by step what Uday Kiran does for a living")
    assert book.named_in("message Uday that I will explain the plan later today")
    assert not book.named_in("explain in depth how a heat pump works in winter")


async def test_a_named_person_never_reaches_a_cloud_model(make_app: MakeApp) -> None:
    from tests.conftest import FakeLLM, reply

    said = "think harder about why Uday Kiran prefers trains over planes"
    for known, asked in ((False, 1), (True, 0)):
        cloud = FakeLLM([reply("From the cloud.")])
        h = make_app([reply("From this PC.")], cloud={"groq": cloud})
        if known:
            h.app.services.names.saw(["Uday Kiran"])
        await h.app.agent.run_turn(said)
        assert len(cloud.requests) == asked


# "Did you mean Karthik?"


def context(h: Harness, said: str = "") -> ToolContext:
    return ToolContext(h.app.settings, h.channel, h.app.services, "s", "t", said=said)


def asking(make_app: MakeApp, *answers: str) -> Harness:
    h = make_app(channel=FakeChannel(answers=answers))
    h.app.services.names.saw(CHATS)
    return h


async def test_a_sure_name_is_not_asked_about(make_app: MakeApp) -> None:
    h = asking(make_app)
    assert await who_is_meant(context(h), "Kartik", CHATS) == "Karthik"
    assert await who_is_meant(context(h), "Bluetooth", CHATS) == "Bluetooth"  # nobody is near
    assert h.channel.questions == []


@pytest.mark.parametrize("answer", ["yes", "Yeah.", "Karthik"])
async def test_a_yes_is_remembered(make_app: MakeApp, answer: str) -> None:
    h = asking(make_app, answer)
    assert await who_is_meant(context(h), "Cartique", ["Karthik", "Lakshmi"]) == "Karthik"
    question, options = h.channel.questions[0]
    assert question == "Did you mean Karthik?"
    assert options == ["Karthik", NOBODY]
    assert await who_is_meant(context(h), "Cartique", CHATS) == "Karthik"
    assert len(h.channel.questions) == 1


async def test_a_no_can_say_who(make_app: MakeApp) -> None:
    h = asking(make_app, "no, Keerthi")
    assert await who_is_meant(context(h), "Cartique", CHATS) == "Keerthi"
    assert h.app.services.names.learned() == {"cartique": "Keerthi"}


@pytest.mark.parametrize("answer", ["no", NOBODY, "never mind", ""])
async def test_somebody_else_is_nobody_here(make_app: MakeApp, answer: str) -> None:
    h = asking(make_app, answer)
    assert await who_is_meant(context(h), "Cartique", CHATS) == "Cartique"
    assert h.app.services.names.learned() == {}


async def test_a_bare_yes_to_two_names_teaches_nothing(make_app: MakeApp) -> None:
    h = asking(make_app, "yes")
    pool = ["Ravi Kumar", "Ravi Teja"]
    assert await who_is_meant(context(h), "Ravy", pool) in pool
    assert h.app.services.names.learned() == {}


async def test_no_answer_does_nothing(make_app: MakeApp, monkeypatch: pytest.MonkeyPatch) -> None:
    class Silent(FakeChannel):
        async def ask(self, question: str, options: Any = None) -> str:
            await asyncio.Event().wait()
            return ""

    monkeypatch.setattr(names_module, "ASK_TIMEOUT_S", 0.01)
    h = make_app(channel=Silent())
    h.app.services.names.saw(CHATS)
    with pytest.raises(ToolError, match="no answer"):
        await who_is_meant(context(h), "Cartique", CHATS)


def test_which_answer_was_chosen() -> None:
    options = ["Ravi", "Ravi Kumar", NOBODY]
    assert match_option("Ravi Kumar please", options) == "Ravi Kumar"
    assert match_option("Ravindra", options) == "Ravindra"
    assert match_option("not Ravi Kumar", ["Ravi Kumar", NOBODY]) == "not Ravi Kumar"
    assert match_option("the other one", options) == "Ravi Kumar"
    assert match_option("somebody else", options) == NOBODY


# In the tools


async def call(h: Harness, tool: str, said: str = "", **args: Any) -> Any:
    return await h.app.agent.executor.run(ToolCall("c1", tool, json.dumps(args)), context(h, said))


async def test_a_message_finds_the_contact_it_misheard(make_app: MakeApp) -> None:
    h = make_app(channel=FakeChannel(answers=["yes"]))
    h.app.services.contacts.add("Karthik", "+91 90000 00001")
    said = "tell Cartique I am late"
    outcome = await call(h, "send_whatsapp", said, contact="Cartique", message="I am late")
    assert outcome.result.ok
    assert h.channel.questions[0][0] == "Did you mean Karthik?"
    assert "Karthik" in h.channel.requests[0].summary  # and it is still read back
    assert h.app.services.names.likely()[0] == "Karthik"


async def test_a_contact_nobody_is_near_to_is_still_not_found(make_app: MakeApp) -> None:
    h = make_app()
    h.app.services.contacts.add("Karthik", "+91 90000 00001")
    outcome = await call(h, "send_whatsapp", "tell Bob hi", contact="Bob", message="hi")
    assert not outcome.result.ok
    assert h.channel.questions == []


async def test_no_i_meant_teaches_the_name(make_app: MakeApp, monkeypatch: Any) -> None:
    h = make_app()
    book = h.app.services.names
    book.saw(["Keerthi", "Karthik"])
    book._heard_as["keerthi"] = "Kirti"
    book.corrected("Keerthi", "Karthik")
    assert book.learned() == {"kirti": "Karthik"}


# Where the names come from


async def test_names_from_notifications_and_an_open_whatsapp(
    make_app: MakeApp, desktop: FakeDesktop, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = make_app()
    window = desktop.add("WhatsApp", "WhatsApp.Root")
    before = desktop.foreground
    monkeypatch.setattr(whatsapp_ui, "chats", lambda hwnd: [Chat("Swathi")])
    now = datetime(2026, 12, 30, 9, 0)
    store = h.app.services.notifications.store
    monkeypatch.setattr(
        store,
        "recent",
        lambda include_read: [
            Stored(1, "WhatsApp", "Karthik (3 messages)", "hi", now, False),
            Stored(2, "Slack", "Build bot", "done", now, False),
        ],
    )
    with pytest.raises(TimeoutError):  # it looks, and then waits for the next time
        async with asyncio.timeout(0.5):
            await watch_names(h.app.services)
    assert set(h.app.services.names.all()) == {"Karthik", "Swathi"}
    assert desktop.foreground == before
    assert window.hwnd


async def test_a_closed_whatsapp_stays_closed(desktop: FakeDesktop) -> None:
    assert await chats_shown() == []


# The command line


def test_the_names_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert main(["names"]) == 0
    assert "0 names" in capsys.readouterr().out
    assert main(["names", "add", "Karthik"]) == 0
    assert main(["names", "teach", "cartique", "karthik"]) == 0
    assert main(["names", "teach", "karthik", "Ravi"]) == 1
    capsys.readouterr()
    assert main(["names", "list"]) == 0
    out = capsys.readouterr().out
    assert "1 names" in out or "1 name" in out
    assert "cartique" in out
    assert main(["names", "forget", "cartique"]) == 0
    assert main(["names", "forget", "nobody"]) == 1
    assert main(["names", "clear"]) == 0
