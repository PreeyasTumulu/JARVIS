"""Hands-free listening: was that said to Jarvis, or to somebody in the room? (ADR-127)

With an open microphone nothing marks a command: no key, no "Hey Jarvis". Every sentence is
transcribed on this laptop and then judged here, cheapest test first:

1. Your name for it. "Jarvis, ..." is always for Jarvis.
2. A whole command with one meaning ("open calculator", "ten plus ten", "next song"). The router
   already knows these without a model, and people rarely say them to each other.
3. Clearly talk between people ("did you eat", "I think we should ..."): ignored at once.
4. What is left has the shape of a request ("find my resume", "close the door"). The local model
   says whether a computer could be meant.

When in doubt the answer is no: a command you have to repeat with "Jarvis" in front is annoying,
and one nobody gave is worse. The judge is always the local model, and a sentence that was not
for Jarvis is dropped here: it is not shown, logged, stored, or sent anywhere.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from jarvis.core.hinglish import is_hindi
from jarvis.llm.types import LLMError
from jarvis.voice.phrases import is_named, is_stop_command, normalize, plain, strip_wake_word

log = logging.getLogger(__name__)

FOLLOW_UP_S = 10.0  # after Jarvis answered, the next words are probably still for it
JUDGE_TIMEOUT_S = 4.0
MAX_WORDS = 40  # nobody gives a command this long without a name in it


Judge = Callable[[list[dict[str, Any]]], Awaitable[float]]


class Why(StrEnum):
    """Why something was taken or left. The log gets this and never the words."""

    NAMED = "named"
    COMMAND = "command"
    JUDGED = "judged"
    TALK = "talk"
    JUDGED_TALK = "judged_talk"
    PLAYING = "playing"  # the PC was playing something, so nothing was guessed
    NO_JUDGE = "no_judge"


@dataclass(frozen=True)
class Verdict:
    for_jarvis: bool
    why: Why


@dataclass(frozen=True)
class Exchange:
    """What was last said between you and Jarvis, and how long ago it ended."""

    you: str
    jarvis: str
    ago_s: float


_ABOUT_JARVIS = re.compile(r"\bjarvis\b", re.I)  # not to it: "I showed Jarvis to my friend"

# How a request to a computer starts, once "can you please" is gone.
_VERBS = (
    "open|launch|start|run|close|quit|exit|play|pause|resume|stop|skip|mute|unmute|turn|set|"
    "increase|decrease|raise|lower|reduce|switch|go|show|hide|minimi[sz]e|maximi[sz]e|move|put|"
    "snap|find|search|google|look|check|read|tell|remind|wake|note|jot|write|type|dictate|"
    "take|make|create|add|delete|remove|save|copy|paste|send|message|text|call|ring|email|reply|"
    "translate|summari[sz]e|explain|calculate|compute|work|convert|count|define|spell|give|get|"
    "restart|reboot|shut|lock|scroll|click|press|select|undo|redo|zoom|refresh|download|print|"
    "schedule|cancel|dim|brighten|bring|focus|connect|disconnect|enable|disable|improve|rewrite|"
    "fix|shorten|answer|repeat|continue|list|name|compare|plan|draft|begin|end|finish|track|"
    "record|edit|rename|share|attach|upload|install|sort|highlight|rotate|crop|paraphrase|"
    "proofread|correct|describe|analy[sz]e|suggest|recommend|generate|format|solve|enter|insert|"
    "replace|change|adjust|pin|archive|use|compose"
)
_QUESTIONS = (
    "what|what's|whats|who|who's|when|when's|where|where's|which|why|how|how's|is|are|does|will|"
    "do i|did i|have i|am i|can i|should i"
)
_REQUEST = re.compile(rf"^(?:{_VERBS}|{_QUESTIONS})\b", re.I)
# "I want to hear some jazz" is a request too; every other "I ..." is somebody talking.
_WISH = re.compile(
    r"^(?:i want to (?:hear|listen|watch|see|open|play)|i'd like to (?:hear|listen|watch|see)|"
    r"let me (?:hear|see)|let's (?:hear|play|watch))\b",
    re.I,
)
# Words for the people in the room. Jarvis is never "you guys", and is not part of "we".
_PEOPLE = re.compile(
    r"\b(?:did you|have you|haven't you|didn't you|are you|aren't you|were you|"
    r"do you(?! (?:say|spell|pronounce|convert|calculate)\b)|don't you|will you be|"
    r"would you mind|if you want|when you|you guys|you all|you should|"
    r"your (?:mom|mum|dad|phone|room|house|turn|place|brother|sister)|everyone|everybody|"
    r"someone|somebody|anyone|we|we're|we'll|we've|us|our|ours|bro|dude|yaar|bhai|sir|ma'am|"
    r"honey|babe|guys)\b",
    re.I,
)

# What comes after this is what a message, note, or document will say, and that may well be about
# "us": "send mom a message that we are late". Not "text me ...": that is said to a person.
_CONTENT = re.compile(
    r"^.*?\b(?:(?:message|text|e-?mail|whatsapp|reply|note|reminder|remind me|draft)\b(?! me\b)"
    r".*?\b(?:that|saying|to|about)|type|write)\b",
    re.I,
)

JUDGE_PROMPT = (
    "You are the listening filter of an assistant that lives in a laptop. The microphone is "
    "always on, so it hears commands and also people talking to each other.\n"
    "The assistant can: open and control apps, files, windows, music, volume and brightness; set "
    "timers, reminders and notes; read and write messages, mail and calendar; type, edit, "
    "translate and summarize text; search the web; do sums; answer general knowledge questions, "
    "prices, news and weather.\n"
    "It cannot touch things in the room, and it knows nothing about the people there.\n"
    "For each sentence answer yes if it is meant for the assistant, and no if it is said to a "
    "person."
)
# Shown as answers it already gave. As a list inside the prompt, Hermes got "find my resume" and
# "who ate my chocolate" the wrong way round.
EXAMPLES = (
    ("play some jazz", "yes"),
    ("can you pass me the salt", "no"),
    ("where did I save my resume", "yes"),
    ("where did you keep my shoes", "no"),
    ("what is the capital of Peru", "yes"),
    ("what did your teacher say", "no"),
    ("open the photos app", "yes"),
    ("open the door", "no"),
    ("turn the brightness up", "yes"),
    ("switch off the geyser", "no"),
    ("send mom a message that I'm late", "yes"),
    ("send me that when you get home", "no"),
    ("how tall is mount everest", "yes"),
    ("who broke my glasses", "no"),
    ("what is a neural network", "yes"),
    ("tell him to wait", "no"),
    ("summarize this article", "yes"),
    ("is dinner ready", "no"),
)
SURE = 0.9  # how likely a yes has to be; 0.5 let twice as much talk through

# Things a person does with their hands, and what people say to be handed something. The model
# alone thought a laptop could turn off a fan.
_BY_HAND = re.compile(
    r"^(?:turn|switch|open|close|shut|check|bring|take|put|clean|wash|get|give|move|hold|make|lock|"
    r"pour|cook|heat|keep|hang|pick)\b.*\b(?:doors?|gate|curtains?|lights?|fan|ac|tv|gas|stove|fridge|"
    r"tap|geyser|heater|tea|coffee|water|milk|food|dinner|lunch|breakfast|plates?|dishes|clothes|"
    r"laundry|shoes|keys|charger|bag|umbrella|trash|garbage|medicine|bed|chair|dog|cat|baby)\b"
    r"|^(?:send|bring|pass|hand|lend|buy|call|show|give) me (?:when|later|back|your)\b"
    r"|^(?:send|give) me\b.*\b(?:later|when|back)\b|^open the windows?\b"
    r"|^(?:bring|pass|hand|lend|buy) me\b|^call me\b"
    r"|^where (?:is|are) my (?:keys|charger|shoes|bag|wallet|glasses|watch|clothes|book)\b",
    re.I,
)


def is_request(text: str) -> bool:
    """Whether it starts the way a request does: "open ...", "what is ..."."""
    return _REQUEST.match(plain(text)) is not None


def shape(text: str) -> bool | None:
    """False for talk between people, None for what may be a request. Never True: how a
    sentence looks is not enough to act on it."""
    said = " ".join(strip_wake_word(text).split())
    if not said or len(said.split()) > MAX_WORDS or _ABOUT_JARVIS.search(said):
        return False
    content = _CONTENT.match(said)
    if _PEOPLE.search(content[0] if content else said):
        return False
    request = plain(said)
    if _BY_HAND.match(request):
        return False
    if _WISH.match(normalize(said)) or _REQUEST.match(request):
        return None
    return False


class Addressee:
    """Decides, for one sentence at a time. `is_command` is the router's word that this is a
    whole command (Agent.is_command); `judge` asks the local model a yes or no question and
    says how likely the yes is (LLMClient.chance_of_yes), or is None without one."""

    def __init__(
        self,
        is_command: Callable[[str], Awaitable[bool]],
        judge: Judge | None,
        *,
        follow_up_s: float = FOLLOW_UP_S,
    ) -> None:
        self._is_command = is_command
        self._judge = judge
        self._follow_up_s = follow_up_s
        self._late: asyncio.Task[float] | None = None  # a judgement nobody waits for any more

    async def decide(
        self,
        text: str,
        *,
        named: bool = False,
        before: Exchange | None = None,
        strict: bool = False,
    ) -> Verdict:
        """`strict`: the PC is playing something, so this may be a film or a song. Then only the
        name or a whole command counts, and nothing is guessed."""
        if named or is_named(text):
            return Verdict(True, Why.NAMED)
        if is_stop_command(text) or await self._is_command(text):
            return Verdict(True, Why.COMMAND)
        if strict:
            return Verdict(False, Why.PLAYING)
        if is_hindi(text):  # people talk to each other in it, and the model judges English
            return Verdict(False, Why.TALK)
        recent = before if before is not None and before.ago_s <= self._follow_up_s else None
        if shape(text) is False and not (recent and _could_follow(text)):
            return Verdict(False, Why.TALK)
        if self._judge is None:
            return Verdict(False, Why.NO_JUDGE)
        chance = await self._chance(self._judge, _question(text, recent))
        if chance is None:
            return Verdict(False, Why.NO_JUDGE)
        return Verdict(chance >= SURE, Why.JUDGED if chance >= SURE else Why.JUDGED_TALK)

    async def _chance(self, judge: Judge, question: list[dict[str, Any]]) -> float | None:
        """The model's answer, or None when it takes too long or fails.

        A late answer is left to finish. Ollama loads a model for the request that needs it, and
        a cancelled request cancels the loading: with 8 seconds to load and 4 to wait, every
        sentence started it again and it was never there (2026-12-27)."""
        if self._late is not None and not self._late.done():
            await asyncio.wait({self._late}, timeout=JUDGE_TIMEOUT_S)
            if not self._late.done():
                return None  # still loading; a second request would only queue behind it
        asked = asyncio.ensure_future(judge(question))
        await asyncio.wait({asked}, timeout=JUDGE_TIMEOUT_S)
        if not asked.done():
            log.info("Hands-free: the model did not answer in time")
            asked.add_done_callback(_forget)
            self._late = asked
            return None
        try:
            return asked.result()
        except LLMError as exc:
            log.info("Hands-free: the model could not judge (%s)", type(exc).__name__)
            return None


def _forget(late: asyncio.Task[float]) -> None:
    if not late.cancelled():
        late.exception()  # looked at, or asyncio reports it as lost


def _question(text: str, before: Exchange | None) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = [{"role": "system", "content": JUDGE_PROMPT}]
    for said, answer in EXAMPLES:
        messages += [{"role": "user", "content": said}, {"role": "assistant", "content": answer}]
    said = strip_wake_word(text)
    if before is not None:
        said = (
            f'(A moment ago somebody asked the assistant "{before.you[:200]}" and it answered '
            f'"{before.jarvis[:200]}". The next sentence may go on from that.)\n{said}'
        )
    return [*messages, {"role": "user", "content": said}]


def _could_follow(text: str) -> bool:
    """Short words right after an answer ("make it ten", "the second one", "and tomorrow")."""
    return len(text.split()) <= 8 and not _PEOPLE.search(text)
