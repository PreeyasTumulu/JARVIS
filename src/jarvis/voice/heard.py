"""App names as speech recognition hears them (ADR-134).

"Open Claude" came back as "open cloud", and the nearest installed app was iCloud. Whisper is told
the names now, and what it still gets wrong is put right here, so the chat shows it, the router
matches it, and the model reads it the way it was said. Only where an app is meant: right after
"open", "switch to", "ask" and the like, never in "save it to the cloud".
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping

# What follows these is an app. After "in" or "new" it is one only in a sentence about sessions
# and chats: "start a new session in cloud", but not "keep a copy in cloud storage".
_APP_NEXT = (
    r"open(?: up)?|launch|start|close|quit|exit|(?:switch|go|jump|change)(?: back| over)? to|"
    r"bring up|focus(?: on)?|minimi[sz]e|maximi[sz]e|ask|tell"
)
_MAYBE_NEXT = r"in|into|on|to|with|new|run|show(?: me)?"
_SESSION = re.compile(r"\b(?:session|chat|project|prompt)s?\b", re.I)
_ENDS_THERE = (
    r"(?=\s*(?:$|[,.;:!?]|(?:and|then|for|to|in|on|with|code|desktop|app|window|session|chat)\b))"
)


def app_names(sounds_like: Mapping[str, str]) -> Callable[[str], str]:
    """A function that puts misheard app names right in one sentence."""
    wanted = {" ".join(heard.casefold().split()): name for heard, name in sounds_like.items()}
    if not wanted:
        return lambda text: text
    heard = "|".join(re.escape(word) for word in sorted(wanted, key=len, reverse=True))
    shape = re.compile(
        rf"\b(?P<before>(?P<sure>{_APP_NEXT})|{_MAYBE_NEXT})\s+(?P<heard>{heard})\b{_ENDS_THERE}",
        re.I,
    )

    def fix(text: str) -> str:
        about_sessions = _SESSION.search(text) is not None

        def one(match: re.Match[str]) -> str:
            if not (match["sure"] or about_sessions):
                return match[0]
            return f"{match['before']} {wanted[' '.join(match['heard'].casefold().split())]}"

        return shape.sub(one, text)

    return fix
