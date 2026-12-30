"""Voice as a UserChannel: confirmations and clarifying questions are spoken and answered aloud."""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING

from jarvis.core.channel import ConfirmationRequest
from jarvis.core.follow_up import corrects
from jarvis.voice.phrases import NOBODY, normalize, parse_yes

if TYPE_CHECKING:
    from jarvis.voice.session import VoiceSession

SAY_YES = 'I want to be sure that it\'s you. Say "yes, go ahead".'
SAY_AGAIN = "I want to be sure that it's you. Please say it again."
NOT_SURE = "I'm not sure that it's you. Please answer on the screen."

_ORDINALS = {
    "first": 0, "one": 0, "1": 0,
    "second": 1, "two": 1, "2": 1, "other": 1,
    "third": 2, "three": 2, "3": 2,
    "fourth": 3, "four": 3, "4": 3,
}  # fmt: skip


async def hear_you(
    session: VoiceSession,
    question: str,
    counts: Callable[[str], bool],
    *,
    again: str = SAY_AGAIN,
    whose: bool = False,
) -> str:
    """Ask, and take an answer that `counts` only in your voice, once Jarvis knows it (ADR-171). Any
    other, such as a no, may come from anybody.

    With the talk key held it may be anybody's too, unless `whose`: a spoken yes to something risky
    is yours or nobody's. After two tries only the key and the screen are left."""
    answer = await session.listen(question, whose=whose)
    tries = 0
    while counts(answer.text) and answer.heard is not None and not answer.heard.you:
        tries += 1
        prompt = again if tries == 1 else NOT_SURE
        answer = await session.listen(prompt, key_only=tries > 1, whose=whose)
    return answer.text


class VoiceChannel:
    name = "voice"

    def __init__(self) -> None:
        self._session: VoiceSession | None = None
        self.said_instead = ""  # after the no to the last question

    def attach(self, session: VoiceSession) -> None:
        self._session = session

    async def confirm(self, request: ConfirmationRequest) -> bool:
        self.said_instead = ""
        # Nothing can be held by voice, so what cannot be undone is said before you answer.
        final = f" {request.final}." if request.final else ""
        question = f"Should I {_lower_first(request.summary)}?{final} Say yes or no."
        answer = await hear_you(self._require(), question, parse_yes, again=SAY_YES, whose=True)
        if corrects(answer):  # "no, to mom" is a no, and says what you want instead (ADR-149)
            self.said_instead = answer
        return parse_yes(answer)

    async def ask(self, question: str, options: Sequence[str] | None = None) -> str:
        said = normalize(question)  # "Did you mean Ravi or Rani?" names them already
        unsaid = [o for o in options or () if o != NOBODY and normalize(o) not in said]
        prompt = f"{question} Options: {', '.join(options or ())}." if unsaid else question
        answer = await hear_you(self._require(), prompt, bool)
        return match_option(answer, options) if options else answer

    def _require(self) -> VoiceSession:
        if self._session is None:
            raise RuntimeError("VoiceChannel used before a VoiceSession was attached")
        return self._session


def match_option(answer: str, options: Sequence[str]) -> str:
    """Map "the second one" or "spotify" to an option; otherwise return the answer unchanged."""
    spoken = normalize(answer)
    for option in options:  # "not Ravi" is no choice of Ravi
        spoken = re.sub(rf"\bnot {re.escape(normalize(option))}\b", "", spoken)
    for option in sorted(options, key=len, reverse=True):  # "Ravi Kumar" before "Ravi"
        if normalize(option) and re.search(rf"\b{re.escape(normalize(option))}\b", spoken):
            return option
    for word in spoken.split():
        index = _ORDINALS.get(word)
        if index is not None and index < len(options):
            return options[index]
    return answer


def _lower_first(text: str) -> str:
    return text[:1].lower() + text[1:] if text else text
