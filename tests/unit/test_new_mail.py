"""New emails on Gmail's page (ADR-159). The page here is a stand-in with the names that Gmail
gives its fields; `scripts/pages_check.py` tries the same on a page in a real browser."""

from __future__ import annotations

from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

from jarvis.core.writing import mail_call
from jarvis.platform.web_page import Part
from jarvis.tools.mail.compose import spoken_address
from jarvis.tools.messaging.contacts import ContactError
from tests.conftest import FakeChannel, FakeDesktop, Harness, MakeApp, reply

RAVI = "Ravi Kumar <ravi@example.com>"


def write(to: str, text: str = "", **more: str) -> tuple[str, dict[str, str]]:
    return "write_email", {"to": to, "text": text, **more}


@pytest.mark.parametrize(
    ("said", "call"),
    [
        ("email ravi saying i will be late", write("ravi", "I will be late")),
        ("Write a new email to Ravi saying I will be late.", write("Ravi", "I will be late.")),
        ("send ravi an email saying the file is ready", write("ravi", "The file is ready")),
        (
            "email ravi dot kumar at example dot com that i'll be there at 5",
            write("ravi.kumar@example.com", "I'll be there at 5"),
        ),
        (
            "send an email to asha about the invoice saying i paid it today",
            write("asha", "I paid it today", subject="The invoice"),
        ),
        ("email ravi", write("ravi")),
        (
            "email ravi, asha and meera at example dot com that dinner is at 8",
            write("ravi, asha, meera@example.com", "Dinner is at 8"),
        ),
        ("send the email", ("send_email", {})),
        (
            "ravi's email is ravi at example dot com",
            ("save_email_address", {"contact": "ravi", "address": "ravi@example.com"}),
        ),
        ("write an email to my manager about the leave on friday", None),  # somebody words it
        ("email this file to my manager", None),
        ("email him that it is done", None),
        ("email ravi the report", None),
        ("send the email to ravi", ("send_email", {})),  # the one that is open
        ("the email is from ravi at example dot com", None),
        ("gmail is slow", None),
        ("my email is full", None),
        ('email ravi saying "call me"', write("ravi", "Call me")),
        ("email mom that she should rest", None),
        ("reply to the email saying yes", None),
        ("any new email", None),
        ("what's ravi's email address", None),
    ],
)
def test_what_is_asked_of_an_email(said: str, call: Any) -> None:
    assert mail_call(said) == call


@pytest.mark.parametrize(
    ("said", "address"),
    [
        ("ravi@example.com", "ravi@example.com"),
        ("Ravi dot Kumar at example dot com", "ravi.kumar@example.com"),
        ("asha underscore 99 at mail dot example dot com", "asha_99@mail.example.com"),
        ("ravi at the rate example.com", "ravi@example.com"),
        ("ravi and asha at example dot com", ""),  # two people
        ("meet me at noon", ""),
        ("ravi", ""),
        ("from ravi at example dot com", ""),
        ("the one i wrote to ravi about at example dot com", ""),
    ],
)
def test_an_address_as_people_say_it(said: str, address: str) -> None:
    assert spoken_address(said) == address


class Gmail:
    """What the page shows after its address was opened, and what Send does to it."""

    def __init__(self, desktop: FakeDesktop) -> None:
        self.desktop = desktop
        self.signed_in = self.sends = self.readable = True
        self.shows_name = ""  # Gmail shows a name in place of the address of someone it knows
        self.sent: list[list[Part]] = []
        self.opened: list[str] = []

    async def open_page(self, url: str, exe: str = "") -> bool:
        self.opened.append(url)
        said = {name: values[0] for name, values in parse_qs(urlsplit(url).query).items()}
        window = self.desktop.add("Compose Mail - Gmail - Brave", "brave")
        self.desktop.foreground = self.window = window.hwnd
        self.desktop.windows.insert(0, self.desktop.windows.pop())  # in front
        address = url if self.signed_in else "https://accounts.google.com/v3/signin"
        self.desktop.addresses[window.hwnd] = address
        self.desktop.parts[window.hwnd] = [
            Part("text", "New Message"),
            Part("text", "To"),
            Part("text", self.shows_name or said["to"].replace(",", " ")),
            Part("field", "Subject", said["su"]),
            Part("field", "Message Body", f"{said['body']} -- Asha" if self.readable else ""),
            Part("button", "Send \u202a(Ctrl-Enter)\u202c"),
            Part("button", "More send options"),
        ]
        self.desktop.on_button = self.send
        return True

    def send(self, hwnd: int) -> None:
        self.sent.append(self.desktop.parts[hwnd])
        if self.sends:
            self.desktop.parts[hwnd] = [Part("text", "Message sent")]

    def write(self, name: str, value: str) -> None:
        self.desktop.parts[self.window] = [
            Part(p.kind, p.name, value) if p.name == name else p
            for p in self.desktop.parts[self.window]
        ]


@pytest.fixture
def gmail(desktop: FakeDesktop, monkeypatch: pytest.MonkeyPatch) -> Gmail:
    page = Gmail(desktop)
    monkeypatch.setattr("jarvis.tools.mail.compose.open_page", page.open_page)
    return page


def talk(make_app: MakeApp, *answers: str, yes: bool = True) -> Harness:
    channel = FakeChannel(confirm=yes, answers=list(answers))
    h = make_app([reply("The model.")] * 4, channel=channel)
    h.app.services.contacts.add("Ravi Kumar", "+910000000002", ["ravi"], email="ravi@example.com")
    return h


async def test_it_is_read_out_and_sent_after_a_yes(make_app: MakeApp, gmail: Gmail) -> None:
    h = talk(make_app)
    result = await h.app.agent.run_turn("email ravi saying i will be late")
    assert "su=I%20will%20be%20late" in gmail.opened[0]
    assert "to=ravi%40example.com" in gmail.opened[0]
    (asked,) = h.channel.requests
    assert asked.summary == (
        f'Send this email to {RAVI}, about "I will be late": "I will be late -- Asha"'
    )
    assert len(gmail.sent) == 1
    assert result.text == "Sent to Ravi Kumar."


async def test_a_no_leaves_it_open_and_send_it_asks_again(make_app: MakeApp, gmail: Gmail) -> None:
    h = talk(make_app, yes=False)
    await h.app.agent.run_turn("email ravi saying i will be late")
    assert gmail.sent == []
    assert len(h.channel.requests) == 1
    gmail.write("Message Body", "I will be ten minutes late")
    await h.app.agent.run_turn("send it")
    assert '"I will be ten minutes late"' in h.channel.requests[1].summary
    assert gmail.sent == []


async def test_what_changes_after_the_yes_is_not_sent(make_app: MakeApp, gmail: Gmail) -> None:
    h = talk(make_app)

    async def confirm(request: Any) -> bool:
        gmail.write("Subject", "Something else")
        return True

    h.channel.confirm = confirm  # type: ignore[method-assign, assignment]
    result = await h.app.agent.run_turn("email ravi saying i will be late")
    assert gmail.sent == []
    assert "changed after you said yes" in result.text


async def test_a_page_that_cannot_be_read_is_left_to_you(make_app: MakeApp, gmail: Gmail) -> None:
    gmail.readable = False
    h = talk(make_app)
    result = await h.app.agent.run_turn("email ravi saying i will be late")
    assert h.channel.requests == []
    assert gmail.sent == []
    assert "press Send yourself" in result.text


async def test_gmail_may_show_the_name_and_no_other_one(make_app: MakeApp, gmail: Gmail) -> None:
    gmail.shows_name = "Ravi Kumar"
    h = talk(make_app)
    await h.app.agent.run_turn("email ravi saying i will be late")
    assert len(gmail.sent) == 1
    gmail.shows_name = "Somebody Else"
    result = await h.app.agent.run_turn("email ravi saying i am here")
    assert len(gmail.sent) == 1
    assert "who the email goes to" in result.text


async def test_a_page_that_stays_open_is_not_called_sent(make_app: MakeApp, gmail: Gmail) -> None:
    gmail.sends = False
    result = await talk(make_app).app.agent.run_turn("email ravi saying i will be late")
    assert "still open" in result.text


async def test_signing_in_is_yours(make_app: MakeApp, gmail: Gmail) -> None:
    gmail.signed_in = False
    h = talk(make_app)
    result = await h.app.agent.run_turn("email ravi saying i will be late")
    assert "sign in first" in result.text
    assert h.channel.requests == []


async def test_what_is_missing_is_asked_for_and_never_made_up(
    make_app: MakeApp, gmail: Gmail
) -> None:
    h = talk(make_app, "asha at example dot com", "dinner is at 8")
    result = await h.app.agent.run_turn("email asha")
    assert [question for question, _ in h.channel.questions] == [
        "I have no email address for asha. What is asha's email address?",
        "The email is empty. What should I say?",
    ]
    assert 'to asha@example.com, about "Dinner is at 8"' in h.channel.requests[0].summary
    assert result.text == "Sent to asha@example.com."


async def test_an_address_is_saved_after_a_yes(make_app: MakeApp, gmail: Gmail) -> None:
    h = talk(make_app)
    result = await h.app.agent.run_turn("ravi's email is ravi dot k at example dot com")
    assert h.channel.requests[0].summary == (
        "Remember ravi.k@example.com as the email address of Ravi Kumar "
        "in place of ravi@example.com"
    )
    assert result.text == "Saved ravi.k@example.com for Ravi Kumar."
    await h.app.agent.run_turn("asha's email address is asha at example dot com")
    asha = h.app.services.contacts.named("asha")
    assert (asha.phone, asha.email) == ("", "asha@example.com")
    told = await h.app.agent.run_turn("message asha that dinner is ready")
    assert "no phone number for asha" in told.text


def test_the_contact_book_takes_addresses(make_app: MakeApp) -> None:
    book = talk(make_app).app.services.contacts
    card = "BEGIN:VCARD\nVERSION:3.0\nFN:Meera\nEMAIL;TYPE=HOME:Meera@Example.com\nEND:VCARD\n"
    assert book.import_vcard(card).added == ["Meera"]
    assert book.named("meera").email == "meera@example.com"
    with pytest.raises(ContactError, match="does not look like an email address"):
        book.set_email("meera", "meera at home")
    with pytest.raises(ContactError, match="phone number or an email address"):
        book.add("Nobody")


async def test_everybody_it_goes_to_is_read_out(make_app: MakeApp, gmail: Gmail) -> None:
    """Gmail shows one by address and another, whom it knows, by name."""
    h = talk(make_app)
    gmail.shows_name = "Ravi Kumar asha@example.com"
    await h.app.agent.run_turn("email ravi and asha at example dot com saying dinner is at 8")
    assert f"Send this email to {RAVI}, asha@example.com," in h.channel.requests[0].summary
    gmail.shows_name = "asha@example.com"  # and Ravi nowhere
    result = await h.app.agent.run_turn(
        "email ravi and asha at example dot com saying lunch is at 1"
    )
    assert len(h.channel.requests) == 1
    assert "who the email goes to" in result.text
    gmail.shows_name = "Ravi Kumar meera@example.com"  # somebody you added yourself
    await h.app.agent.run_turn("email ravi saying i am here")
    assert f"Send this email to {RAVI}, meera@example.com," in h.channel.requests[1].summary
