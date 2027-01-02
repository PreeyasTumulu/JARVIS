"""New emails, on Gmail's own page in your browser (ADR-159): "email Ravi that I'll be late".

`write_email` opens a message with everything filled in. `send_email` reads the address, the
subject, and the text from the page, asks, and presses Send. So there is no password to set up,
what you change on the page before you say yes counts, and an email that Jarvis cannot read back is
left open for you to send.

An address is never guessed: it is one you say, or one you saved for that person.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote, urlencode

from jarvis.tools.apps import front
from jarvis.tools.base import Prepared, Risk, Sensitivity, ToolContext, ToolError, ToolResult
from jarvis.tools.messaging.contacts import Contact, ContactError, key
from jarvis.tools.messaging.names import who_is_meant
from jarvis.tools.messaging.tools import resolve_contact
from jarvis.tools.registry import tool
from jarvis.tools.web import filled
from jarvis.tools.web.filled import Filled, PageForm
from jarvis.tools.web.tabs import browser_exe, chosen_browser, open_page

COMPOSE = "https://mail.google.com/mail/"
SUBJECT = re.compile(r"^subject$", re.I)
GMAIL = PageForm(
    site="Gmail",
    host="mail.google.com",
    needs={"subject": SUBJECT, "text": re.compile(r"^message body$", re.I)},
    button=re.compile(r"^send\b(?!.*\b(?:feedback|options)\b)", re.I),
    may={},
)
ADDRESS = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_NAMED = re.compile(r"^(?P<name>.*?)\s*<(?P<address>[^<>]+)>$")
_TO = re.compile(r"^(?:to|to recipients|recipients|new message)$", re.I)
_OWN = re.compile(r"^(?:google account|from)\b", re.I)  # your own address, not a recipient's
_SPOKEN = (
    (re.compile(r"\s+(?:at the rate(?: of)?|at)\s+", re.I), "@"),
    (re.compile(r"\s*\b(?:dot|point|period)\s+", re.I), "."),
    (re.compile(r"\s*\bunderscore\s+", re.I), "_"),
    (re.compile(r"\s*\b(?:dash|hyphen|minus)\s+", re.I), "-"),
    (re.compile(r"\s*\bplus\s+", re.I), "+"),
)
_NO_ADDRESS = re.compile(r"\b(?:from|to|is|the|for|my|me|this|that|it|a)\s", re.I)
READ_CHARS = 1200  # of the text in the question


def people(to: str) -> list[str]:
    """Everybody named in "Ravi, Asha and Meera"."""
    return [person for person in re.split(r"\s*,\s*(?:and\s+)?|\s+and\s+", to.strip()) if person]


def spoken_address(text: str) -> str:
    """ "Ravi dot Kumar at gmail dot com" as ravi.kumar@example.com, and "" for anything else."""
    said = text.strip(" .,!?;:")
    if len(people(said)) > 1:  # "Ravi and Asha at example dot com" is two people
        return ""
    if ADDRESS.fullmatch(said) is None:
        for pattern, sign in _SPOKEN:
            said = pattern.sub(sign, said)
        if _NO_ADDRESS.search(said):
            return ""
        said = re.sub(r"\s*([@._+-])\s*", r"\1", said)
        whole = said.count("@") == 1 and len(said.split()) <= 3  # "ravi kumar@example.com"
        said = said.replace(" ", "") if whole else said
    return said.casefold() if ADDRESS.fullmatch(said) else ""


def worded(text: str) -> str:
    """Your words as a sentence: "i'll be late" as "I'll be late"."""
    text = re.sub(r"\bi\b(?!\.e)(?=$|[\s',.!?])", "I", text.strip().strip('"').strip())
    return text[:1].upper() + text[1:]


async def _whose(ctx: ToolContext, spoken: str) -> str:
    """ "Ravi Kumar <ravi@example.com>" for one person, or the address alone when you said it."""
    named = _NAMED.match(spoken.strip())
    if named and ADDRESS.fullmatch(named["address"].strip()):
        return f"{named['name']} <{named['address'].strip()}>"
    address = spoken_address(spoken)
    if address:
        return address
    if "@" in spoken:
        raise ToolError(f"'{spoken}' is not an email address. Ask the user what the address is.")
    if not key(spoken):
        raise ToolError("Ask the user who the email is for.")
    found = ctx.services.contacts.find(spoken)
    if not found:  # misheard, maybe
        known = [contact.name for contact in ctx.services.contacts.all()]
        found = ctx.services.contacts.find(await who_is_meant(ctx, spoken, known))
    with_one = [contact for contact in found if contact.email]
    contact: Contact | None = with_one[0] if len(with_one) == 1 else None
    if contact is None and len(found) > 1:
        contact = await resolve_contact(ctx, spoken)
    if contact is None or not contact.email:
        name = contact.name if contact else found[0].name if found else spoken.strip()
        raise ToolError(
            f"I have no email address for {name}. Ask the user what {name}'s email address is."
        )
    return f"{contact.name} <{contact.email}>"


def _addresses(to: str) -> list[str]:
    return [found.casefold() for found in ADDRESS.findall(to)]


def _names(to: str) -> str:
    """Who it goes to, as you would say it."""
    return " and ".join(re.sub(r"\s*<.*>$", "", person) for person in people(to))


def _first_words(text: str) -> str:
    """A subject for an email that was given none."""
    words = re.split(r"(?<=[.!?])\s|\n", text.strip())[0].split()
    return " ".join(words[:8]).rstrip(".,;:") + ("..." if len(words) > 8 else "")


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE, timeout_s=75, egress=True)
async def write_email(ctx: ToolContext, to: str, text: str = "", subject: str = "") -> ToolResult:
    """Write a new email: "email Ravi that I'll be late", "write to my manager about my leave". It
    is read out and sent only after a yes. To answer an email that came in, use reply_email.

    Args:
        to: Who it is for: a name as the user said it, or an address. Never make an address up.
        text: The email itself, worded as the user wants it sent.
        subject: What it is about, in a few words. Leave out if the user did not say.
    """
    url = _address_of(to, subject, text)
    browser, *_ = await chosen_browser(ctx, "")
    opened = await open_page(url, await browser_exe(ctx, browser))
    wanted = " ".join(text.split())
    page = await filled.wait_for(
        GMAIL, lambda p: p.values["subject"] == subject and wanted in p.values["text"]
    )
    who = _names(to)
    data: dict[str, Any] = {"to": to, "subject": subject, "sent": False}
    if page is None:
        return ToolResult.success(
            data={**data, "readable": False},
            speech=f"The email to {who} is open in Gmail, but I can't read the page. Look at it "
            f"and press Send yourself.{front.said(opened)}",
        )
    return ToolResult.success(
        data={**data, "next": {"to": to}}, speech=f"The email to {who} is open in Gmail."
    )


@write_email.preparer
async def _prepare_write_email(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    to = ", ".join([await _whose(ctx, person) for person in people(str(args["to"]))])
    if not to:
        raise ToolError("Ask the user who the email is for.")
    text = str(args.get("text") or "").strip()
    if not text:
        raise ToolError("The email is empty. Ask the user what to say.")
    subject = " ".join(str(args.get("subject") or "").split()) or _first_words(text)
    if len(_address_of(to, subject, text)) > filled.MAX_ADDRESS:
        raise ToolError(
            "That email is too long to fill in. Write a shorter one, and the user can add the "
            "rest on the page."
        )
    return Prepared(
        args={"to": to, "text": text, "subject": subject},
        summary=f'Open an email to {to} in Gmail, about "{subject}": "{text}"',
    )


def _address_of(to: str, subject: str, text: str) -> str:
    said = {"view": "cm", "fs": "1", "to": ",".join(_addresses(to)), "su": subject, "body": text}
    return f"{COMPOSE}?{urlencode(said, quote_via=quote)}"


def recipients(page: Filled, expected: str) -> str:
    """Who the page says it goes to. Gmail shows an address, or the name of someone it knows; a
    name counts only when it is the one that Jarvis filled in."""
    above = page.before(SUBJECT)
    starts = [i for i, part in enumerate(above) if _TO.match(part.name.strip(" :"))]
    region = above[starts[0] :] if starts else above
    said = [f"{p.name} {p.value}" for p in region if not _OWN.match(p.name.strip())]
    addresses = list(dict.fromkeys(a for line in said for a in _addresses(line)))
    known = {_addresses(p)[0]: p.strip() for p in expected.split(",") if _addresses(p)}
    seen = key(" ".join(said))

    def there(address: str, person: str) -> bool:
        names = (key(_names(person)), key(address.split("@")[0]))
        return address in addresses or any(name and name in seen for name in names)

    # Everybody it was filled in for has to be seen, or the question would leave somebody out.
    if all(there(address, person) for address, person in known.items()) and (known or addresses):
        added = [address for address in addresses if address not in known]
        return ", ".join([*known.values(), *added])
    raise ToolError(
        "I can't see on the page who the email goes to, so I did not send it. It is open in "
        "Gmail: look at it and press Send."
    )


@tool(risk=Risk.CONFIRM, sensitivity=Sensitivity.PRIVATE, timeout_s=60)
async def send_email(
    ctx: ToolContext, to: str = "", subject: str = "", text: str = ""
) -> ToolResult:
    """Send the new email that is open in Gmail, after write_email or when the user says "send the
    email". Jarvis reads it from the page and sends it only after the user says yes.

    Args:
        to: Leave out: it is read from the page.
        subject: Leave out: it is read from the page.
        text: Leave out: it is read from the page.
    """
    page = await filled.looked_at(GMAIL, "a new email")
    if (recipients(page, to), page.values["subject"], page.values["text"]) != (to, subject, text):
        raise ToolError("The email changed after you said yes, so I did not send it.")
    who = _names(to)
    if await filled.press(GMAIL, page):
        return ToolResult.success(data={"to": to, "sent": True}, speech=f"Sent to {who}.")
    return ToolResult.success(
        data={"to": to, "sent": None, "checked": False},
        speech=f"I pressed Send for {who}, but the email is still open. Have a look at Gmail.",
    )


@send_email.preparer
async def _prepare_send_email(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    page = await filled.looked_at(GMAIL, "a new email")
    expected = str(args.get("to") or "")
    to = recipients(page, expected)
    subject, text = page.values["subject"], page.values["text"]
    if not text:
        raise ToolError("The email that is open has no text yet, so I did not send it.")
    more = f"... and {len(text) - READ_CHARS} more characters" if len(text) > READ_CHARS else ""
    about = f'about "{subject}"' if subject else "without a subject"
    return Prepared(
        args={"to": to, "subject": subject, "text": text},
        summary=f'Send this email to {to}, {about}: "{text[:READ_CHARS]}{more}"',
        risk=Risk.CONFIRM,
        reason="sending an email always asks first",
    )


@tool(risk=Risk.CONFIRM, sensitivity=Sensitivity.PRIVATE)
async def save_email_address(ctx: ToolContext, contact: str, address: str) -> ToolResult:
    """Remember somebody's email address: "Ravi's email is ravi at example dot com".

    Args:
        contact: Whose it is, as the user said it.
        address: The email address, as the user said it.
    """
    try:
        saved = ctx.services.contacts.set_email(contact, address)
    except ContactError as exc:
        raise ToolError(str(exc)) from exc
    return ToolResult.success(
        data={"contact": saved.name, "address": saved.email},
        speech=f"Saved {saved.email} for {saved.name}.",
    )


@save_email_address.preparer
async def _prepare_save_email_address(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    address = spoken_address(str(args["address"]))
    if not address:
        raise ToolError(
            f"'{args['address']}' is not an email address. Ask the user what the address is."
        )
    spoken = str(args["contact"]).strip()
    found = ctx.services.contacts.find(spoken)
    if len(found) > 1:
        found = [await resolve_contact(ctx, spoken)]
    name = found[0].name if found else " ".join(re.sub(r"^my\s+", "", spoken, flags=re.I).split())
    if not key(name):
        raise ToolError("Ask the user whose email address it is.")
    before = f" in place of {found[0].email}" if found and found[0].email else ""
    return Prepared(
        args={"contact": name, "address": address},
        summary=f"Remember {address} as the email address of {name}{before}",
        risk=Risk.CONFIRM,
        reason="your emails to them will go there",
    )
