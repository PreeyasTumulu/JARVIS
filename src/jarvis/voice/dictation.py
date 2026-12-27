"""Dictation: hold a hotkey, speak, and the text appears where the cursor is, in any app (ADR-054).

No model touches the text. Whisper already punctuates; rules then turn spoken commands into
punctuation ("new line", "comma", "full stop"), drop fillers ("um", "uh"), take back the last
sentence ("scratch that"), spell your own words your way, and fill in your snippets (ADR-119).

A few characters are typed as Unicode keystrokes, so the clipboard is untouched. Anything longer
is pasted, because typing is paced for slow apps (about 12 ms a character, so a sentence would
take a second) and a paste is there at once: the clipboard is borrowed, marked to stay out of
Win+V history, and put back afterwards.

Line breaks are Shift+Enter, never Enter, so a "new line" in a chat box cannot send the message.
"""

from __future__ import annotations

import logging
import os
import re
import time
from collections.abc import Mapping, Sequence

from rapidfuzz import fuzz

from jarvis.config import DictationSettings, SafetySettings
from jarvis.platform import clipboard, sendinput, windows

log = logging.getLogger(__name__)

VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_RETURN = 0x0D
VK_V = 0x56
MODIFIER_KEYS = (VK_SHIFT, VK_CONTROL, VK_MENU, 0x5B, 0x5C)  # and both Windows keys
RELEASE_WAIT_S = 2.0  # the hotkey's Ctrl and Alt may still be down when its letter comes up
PASTE_SETTLE_S = 0.5  # apps read a pasted clipboard late; restoring sooner pastes the old text

_PUNCT = r"[ \t,.;:!?]*"  # Whisper's own punctuation around a command; never a line break
_COMMANDS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(rf"{_PUNCT}\bnew paragraph\b{_PUNCT}", re.IGNORECASE), "\n\n"),
    (re.compile(rf"{_PUNCT}\bnew line\b{_PUNCT}", re.IGNORECASE), "\n"),
    (re.compile(rf"{_PUNCT}\bfull stop\b{_PUNCT}", re.IGNORECASE), ". "),
    (re.compile(rf"{_PUNCT}\bquestion mark\b{_PUNCT}", re.IGNORECASE), "? "),
    (re.compile(rf"{_PUNCT}\bexclamation (?:mark|point)\b{_PUNCT}", re.IGNORECASE), "! "),
    (re.compile(rf"{_PUNCT}\bsemicolon\b{_PUNCT}", re.IGNORECASE), "; "),
    (re.compile(rf"{_PUNCT}\bcomma\b{_PUNCT}", re.IGNORECASE), ", "),
    # "period" is also a word ("a trial period"), so only as the very last word.
    (re.compile(rf"{_PUNCT}\bperiod{_PUNCT}$", re.IGNORECASE), "."),
]
# A filler takes the comma Whisper put before it: "we should, uh, ship it" is "we should ship it".
_FILLERS = re.compile(
    r"(?:,\s*)?(?<![\w'])(?:u+m+|u+h+|e+r+m+|hm+|mm+)(?![\w']),?\s*", re.IGNORECASE
)
_SENTENCE_START = re.compile(r"(^|[.?!]\s+|\n\s*)([a-z])")


# "I'll come at five. Scratch that. I'll come at six." Only as its own phrase, so "scratch that
# itch" stays.
_SCRATCH = re.compile(
    r"[\s,.;:!?]*\b(?:scratch|strike) that\b(?=\s*(?:[,.;:!?]|$))[\s,.;:!?]*", re.I
)
_LAST_SENTENCE = re.compile(r"[^.?!\n]*$")
_TOKEN = re.compile(r"\w+(?:[.'-]\w+)*")
MAX_JOINED = 4  # "chroma d b" is three words Whisper made of one
ALIKE = 82  # how close a heard word must be to one of yours
FUZZY_FROM = 7  # letters; short words are too easily something else


class DictationError(Exception):
    """Something to tell the user: the text could not be put anywhere."""


def take_back(text: str) -> str:
    """Drop each "scratch that", with the sentence before it."""
    while (match := _SCRATCH.search(text)) is not None:
        before = _LAST_SENTENCE.sub("", text[: match.start()])
        text = f"{before.rstrip()} {text[match.end() :]}".strip()
    return text


def _plain(text: str) -> str:
    return re.sub(r"[\W_]+", "", text).casefold()


def respell(text: str, words: Sequence[str]) -> str:
    """Your own words, spelled your way: "lang graph" is LangGraph, and "superbase" Supabase.

    Whisper splits or misspells names it does not know. A run of up to four words that is one of
    yours without its spaces and capitals becomes yours; one or two that are nearly one of yours
    do too, when they start with the same letter."""
    wanted = {_plain(word): word for word in words if _plain(word)}
    if not wanted:
        return text
    out: list[str] = []
    tokens = list(_TOKEN.finditer(text))
    at = index = 0
    while index < len(tokens):
        for size in range(min(MAX_JOINED, len(tokens) - index), 0, -1):
            start, end = tokens[index].start(), tokens[index + size - 1].end()
            heard = text[start:end]
            if re.search(r"[,.;:!?\n]\s", heard):
                continue  # not across a comma or a sentence
            mine = wanted.get(_plain(heard)) or _nearly(tokens[index : index + size], wanted)
            if mine is not None:
                out += [text[at:start], mine]
                at, index = end, index + size
                break
        else:
            index += 1
    return "".join(out) + text[at:]


def _nearly(heard: Sequence[re.Match[str]], wanted: Mapping[str, str]) -> str | None:
    """One of your words that one word, or two run together, almost is. Two only when neither is
    yours by itself: "PyTorch for" is not a misspelled PyTorch, and the "for" must stay."""
    if len(heard) > 2:
        return None
    if len(heard) == 2 and any(
        _plain(word.group()) in wanted or _nearly([word], wanted) for word in heard
    ):
        return None
    plain = _plain("".join(word.group() for word in heard))
    if len(plain) < FUZZY_FROM:
        return None
    for mine, word in wanted.items():
        close = len(mine) >= FUZZY_FROM and mine[0] == plain[0] and plain != f"{mine}s"
        if close and abs(len(mine) - len(plain)) <= 1 and fuzz.ratio(mine, plain) >= ALIKE:
            return word
    return None


def fill_snippets(text: str, snippets: Mapping[str, str]) -> str:
    """Put your saved text where you say its name ("my work address")."""
    for name, value in sorted(snippets.items(), key=lambda item: -len(item[0])):
        spoken = r"[\s,-]+".join(re.escape(word) for word in name.split())
        if re.fullmatch(rf"\s*{spoken}[\s.,!?]*", text, re.I):
            return value  # nothing else was said: exactly the snippet
        text = value.join(re.split(rf"\b{spoken}\b", text, flags=re.I))
    return text


def format_dictation(
    text: str,
    *,
    spoken_commands: bool = True,
    remove_fillers: bool = True,
    words: Sequence[str] = (),
    snippets: Mapping[str, str] | None = None,
) -> str:
    """Whisper's text as it should land in the document."""
    text = " ".join(text.split())
    if remove_fillers:
        text = _FILLERS.sub(" ", text)
    text = respell(text, words)
    if spoken_commands:
        text = take_back(text)
        for pattern, replacement in _COMMANDS:
            text = pattern.sub(replacement, text)
    text = re.sub(r"[ \t]*\n[ \t]*", "\n", text)
    text = re.sub(r" {2,}", " ", text)
    text = re.sub(r" ([,.;:!?])", r"\1", text).strip(" ")
    if not re.search(r"\w", text):
        return ""  # only a filler and its punctuation
    text = _SENTENCE_START.sub(lambda m: m.group(1) + m.group(2).upper(), text)
    if words:  # "npm" stays "npm" at the start of a sentence
        text = respell(text, words)
    if snippets:
        text = fill_snippets(text, snippets)
    if text and text[-1] in ".?!,;:":
        text += " "  # the next dictation then starts a new word
    return text


class Inserter:
    """Puts dictated text into the focused window. Blocking: call it from a worker thread."""

    def __init__(self, cfg: DictationSettings, safety: SafetySettings | None = None) -> None:
        self._cfg = cfg
        self._safety = safety or SafetySettings()

    def place(self) -> int:
        """The window typing by voice would go to, or a DictationError that says why not.

        A key press shows that you mean this window. Words alone do not, so a terminal, where a
        line can be a command, and the windows Jarvis never touches are left out (ADR-128)."""
        from jarvis.tools.base import Risk
        from jarvis.tools.ui import guard

        self._check_target()
        hwnd = windows.foreground_window()
        exe = windows.process_name(windows.window_pid(hwnd)).casefold().removesuffix(".exe")
        if exe in guard.TERMINALS:
            raise DictationError("I don't type into a terminal by voice. Use the dictation key.")
        risk, reason = guard.app_ui_risk(exe, exe, self._safety)
        if risk is Risk.BLOCKED:
            raise DictationError(f"I don't type there: {reason}.")
        return hwnd

    def insert(self, text: str, window: int | None = None) -> str:
        """Format and insert. Returns "typed", "pasted", or "" when nothing was left to insert.
        With `window`, only while that window is still in front."""
        text = format_dictation(
            text,
            spoken_commands=self._cfg.spoken_commands,
            remove_fillers=self._cfg.remove_fillers,
            words=self._cfg.words,
            snippets=self._cfg.snippets,
        )
        if not text.strip():
            return ""
        try:
            if window is not None and windows.foreground_window() != window:
                raise DictationError("You switched windows, so I stopped typing.")
            return self._put(text)
        except (DictationError, OSError) as exc:
            raise DictationError(self._rescue(text, exc)) from exc

    def _rescue(self, text: str, why: Exception) -> str:
        """Two minutes of talking must not be gone because no window had the focus. What to say."""
        reason = str(why) if isinstance(why, DictationError) else "I couldn't type that."
        if self._can_borrow_clipboard():
            try:
                clipboard.set_text(text, private=True)
            except OSError:
                log.warning("The dictation could not be put on the clipboard either")
            else:
                return f"{reason} It's on the clipboard: press Control V where you want it."
        return reason

    def _put(self, text: str) -> str:
        if not sendinput.wait_for_keys_released(MODIFIER_KEYS, RELEASE_WAIT_S):
            # Typed with Ctrl held, "a" would select everything and "w" close the tab.
            raise DictationError("A key is still held down, so I didn't type it.")
        self._check_target()
        if len(text) <= self._cfg.paste_over_chars or not self._can_borrow_clipboard():
            self._type(text)
            return "typed"
        self._paste(text)
        return "pasted"

    @staticmethod
    def _check_target() -> None:
        hwnd = windows.foreground_window()
        if not hwnd:
            raise DictationError("No window has the focus, so there is nowhere to type.")
        pid = windows.window_pid(hwnd)
        if pid and sendinput.is_elevated(pid) and not sendinput.is_elevated(os.getpid()):
            raise DictationError(
                "That window runs as administrator, so Windows blocks typing into it."
            )

    @staticmethod
    def _can_borrow_clipboard() -> bool:
        """Only text can be put back, so an image or copied files on the clipboard mean typing."""
        try:
            return not clipboard.holds_other_data()
        except OSError:
            return False

    @staticmethod
    def _type(text: str) -> None:
        for index, line in enumerate(text.split("\n")):
            if index:
                sendinput.press_combo([VK_SHIFT], VK_RETURN)
            if line:
                sendinput.type_unicode(line)

    def _paste(self, text: str) -> None:
        try:
            paste_text(text)
        except OSError as exc:
            log.info("Clipboard busy (%s); typing the dictation instead", exc)
            self._type(text)


def paste_text(text: str) -> None:
    """Paste into the focused window through a borrowed clipboard, then put the clipboard back.

    The text is kept out of Win+V history. Raises OSError, before pressing anything, when the
    clipboard is busy. Blocking.
    """
    previous = clipboard.get_text()
    clipboard.set_text(text, private=True)
    try:
        sendinput.press_combo([VK_CONTROL], VK_V)
        time.sleep(PASTE_SETTLE_S)
    finally:
        try:
            if previous is None:
                clipboard.clear()
            else:
                clipboard.set_text(previous, private=True)
        except OSError:
            log.warning("Could not put the clipboard back after pasting")
