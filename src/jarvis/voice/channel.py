"""Voice as a UserChannel: confirmations and clarifying questions are spoken and answered aloud."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import TYPE_CHECKING

from jarvis.core.channel import ConfirmationRequest
from jarvis.core.follow_up import corrects
from jarvis.voice.phrases import NOBODY, normalize, parse_yes

if TYPE_CHECKING:
    from jarvis.voice.session import VoiceSession

_ORDINALS = {
    "first": 0, "one": 0, "1": 0,
    "second": 1, "two": 1, "2": 1, "other": 1,
    "third": 2, "three": 2, "3": 2,
    "fourth": 3, "four": 3, "4": 3,
}  # fmt: skip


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
        answer = await self._require().ask_and_listen(question)
        if corrects(answer):  # "no, to mom" is a no, and says what you want instead (ADR-149)
            self.said_instead = answer
        return parse_yes(answer)

    async def ask(self, question: str, options: Sequence[str] | None = None) -> str:
        said = normalize(question)  # "Did you mean Ravi or Rani?" names them already
        unsaid = [o for o in options or () if o != NOBODY and normalize(o) not in said]
        prompt = f"{question} Options: {', '.join(options or ())}." if unsaid else question
        answer = await self._require().ask_and_listen(prompt)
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
