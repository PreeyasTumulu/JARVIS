"""Exact short commands that run a tool without asking the model (ADR-056).

"Pause the music" needs no reasoning, and waiting 2 to 3 seconds for an 8B model to pick
media_control makes it feel broken. Only whole, exact phrases match, after the wake word and a
"please" are removed, so anything longer or unusual still goes to the model. The call still goes
through the executor: the policy gate, the audit log, and the events all see it.
"""

from __future__ import annotations

import json
import re

from jarvis.tools.system.arithmetic import spoken_math
from jarvis.voice.phrases import normalize, plain, polite_start, strip_wake_word

_MEDIA_NOUNS = ("", " the music", " music", " the song", " the video", " it", " playback")

MEDIA: dict[str, str] = {
    **{f"pause{noun}": "pause" for noun in _MEDIA_NOUNS},
    **{f"resume{noun}": "play" for noun in _MEDIA_NOUNS},
    **{f"unpause{noun}": "play" for noun in _MEDIA_NOUNS},
    **{f"stop{noun}": "pause" for noun in _MEDIA_NOUNS if noun not in ("", " it")},
    "play": "play",
    "play the music": "play",
    "play music": "play",
    "play the song": "play",
    "play a song": "play",
    "play some music": "play",
    "continue playing": "play",
    "keep playing": "play",
    **{f"{verb} {noun}": "next" for verb in ("next", "skip") for noun in ("song", "track")},
    **{f"skip {noun}": "next" for noun in ("this song", "this track", "this", "it")},
    "skip": "next",
    "play the video": "play",
    "play this video": "play",
    "continue the video": "play",
    "next video": "next",
    "play next video": "next",
    "play the next video": "next",
    "go to the next video": "next",
    "skip this video": "next",
    "skip the video": "next",
    "skip to the next video": "next",
    "previous video": "previous",
    "play the previous video": "previous",
    "go to the previous video": "previous",
    "play the next song": "next",
    "play next song": "next",
    **{f"{verb} {noun}": "previous" for verb in ("previous", "last") for noun in ("song", "track")},
    "play the previous song": "previous",
    "play previous song": "previous",
    "go back a song": "previous",
}
BRIEFING = {
    "good morning",
    "brief me",
    "morning briefing",
    "my briefing",
    "give me my briefing",
    "daily briefing",
    "what's my day look like",
    "how does my day look",
    "how does my day look like",
    "what does my day look like",
}
NOW_PLAYING = {
    "what's playing",
    "what is playing",
    "what's this song",
    "what is this song",
    "what song is this",
    "which song is this",
    "what song is playing",
    "what's the song",
    "who sings this",
}
HANG_UP = {
    "hang up",
    "hang up the call",
    "end call",
    "end the call",
    "end this call",
    "cut the call",
    "disconnect the call",
}
NOTES_START = {
    "take notes",
    "start taking notes",
    "start notes",
    "start the notes",
    "take meeting notes",
    "start meeting notes",
    "start the notetaker",
    "take notes of this meeting",
    "take notes for this meeting",
    "take notes of this call",
    "take notes for this call",
    "transcribe this meeting",
    "transcribe this call",
}
NOTES_STOP = {
    "stop taking notes",
    "stop notes",
    "stop the notes",
    "end notes",
    "end the notes",
    "finish the notes",
    "stop meeting notes",
    "end meeting notes",
    "stop the notetaker",
    "stop transcribing",
}
HANDS_FREE_ON = {
    "start listening",
    "keep listening",
    "hands free on",
    "hands free mode",
    "hands free mode on",
    "turn on hands free",
    "turn on hands free mode",
    "start hands free mode",
}
HANDS_FREE_OFF = {
    "stop listening",
    "hands free off",
    "hands free mode off",
    "turn off hands free",
    "turn off hands free mode",
    "stop hands free mode",
}
LEARN_VOICE = {
    f"{verb} my voice{again}"
    for verb in ("learn", "train", "recognize", "recognise", "remember", "know")
    for again in ("", " again")
}
FORGET_VOICE = {"forget my voice", "delete my voice"}
_IN_HINDI = ("hindi", "hindi and hinglish", "hinglish", "hindi too", "hindi commands")
HINDI_ON = {
    f"{start} {hindi}"
    for start in ("understand", "learn", "start understanding", "listen to", "turn on", "enable")
    for hindi in _IN_HINDI
} | {"can you understand hindi", "do you understand hindi", "do you speak hindi"}
HINDI_OFF = {
    f"{start} {hindi}"
    for start in ("stop understanding", "stop listening to", "turn off", "disable", "forget")
    for hindi in _IN_HINDI
}
# The old ear writes "air" or "year" for "ear" now and then, "hero" for "hearing", and has to be
# told all the same.
_EAR = ("hearing", "ear", "ears", "air", "year", "here", "e", "era", "eer", "hear", "hero",
        "herring", "earring", "hearings")  # fmt: skip
_BETTER_EAR = (*(f"{which} {ear}" for which in ("better", "quick") for ear in _EAR),)
_BETTER_EAR += ("better speech model",)
EAR_ON = {
    f"{start} {ear}"
    for start in ("use the", "use", "turn on the", "get the", "get", "download the")
    for ear in _BETTER_EAR
} | {"hear me better", "listen better", "understand me better", "improve your hearing"}
EAR_OFF = {
    f"{start} {ear}"
    for start in ("stop using the", "turn off the", "forget the", "delete the", "remove the")
    for ear in _BETTER_EAR
} | {"go back to whisper", "use whisper alone", "hear me like before", "hear me as before"}
EAR_OFF |= {f"{start} the old {ear}" for start in ("go back to", "use") for ear in _EAR}
SHOW_AROUND = {
    f"{start}{end}"
    for start in ("show me around", "introduce yourself", "give me a tour", "show me the tour")
    for end in ("", " again")
}
TASKS = {
    f"{start}{end}"
    for start in (
        "what are you working on",
        "what else are you working on",
        "what are you still working on",
        "are you still working on something",
        "what is running",
        "what's running",
        "what tasks are running",
        "list the running tasks",
        "what are you doing in the background",
    )
    for end in ("", " right now", " now", " in the background")
}
STOP_ALL = {
    f"{start} {what}"
    for start in ("stop", "cancel", "end")
    for what in ("everything", "all tasks", "all the tasks", "all of them", "everything now")
}
STOP_ONE = re.compile(
    r"(?:stop|cancel|end) (?:"
    r"(?:the |that )?(?:background task|task in the background|last task)()|"
    r"(?:the )?(?:task (?:about|with|for) )(?:the )?(.+)|"
    r"(?:the )?(.+?) (?:task|in the background)|"
    r"working on (?:the )?(.+))"
)
LINK_PHONE = {
    "link my phone",
    "link your phone",
    "link a phone",
    "pair my phone",
    "pair a phone",
    "link my phone to this pc",
    "link my phone to the pc",
    "link my phone with you",
}
PHONES_LINKED = {"which phones are linked", "is my phone linked", "which phone is linked"}
UNLINK_PHONE = {"unlink my phone", "unpair my phone", "unlink the phone", "remove my phone"}
UPDATE_NOW = {"update yourself", "update jarvis", "install the update", "install your update"}
UPDATE_THERE = {
    "are you up to date",
    "is there an update for you",
    "is there a new version of you",
    "is there a new version of jarvis",
    "is there a jarvis update",
    "check for a jarvis update",
    "check for jarvis updates",
    "which version are you",
    "what version are you",
}
WHAT_YOU_CAN = {
    "help",
    "help me",
    "what can you do",
    "what can you do for me",
    "what can i say",
    "what can i ask",
    "what can i ask you",
    "what are you able to do",
    "what do you do",
    "how do you work",
    "how do i use you",
}
IMPROVE_PROMPT = {
    f"{verb} {which} prompt"
    for verb in ("improve", "enhance", "polish", "upgrade", "fix")
    for which in ("my", "this", "the")
} | {"make my prompt better", "make this prompt better", "make the prompt better"}
OPEN_CHAT = {
    "open jarvis",
    "show jarvis",
    "open the chat",
    "open the chat window",
    "open jarvis chat",
    "show the chat",
    "open your window",
}
RING_PHONE = {
    "ring my phone",
    "find my phone",
    "where is my phone",
    "where's my phone",
    "i can't find my phone",
    "i cant find my phone",
}
FOCUS_START = {
    "start a focus session",
    "start focus session",
    "start my focus session",
    "start focus mode",
    "focus mode on",
}
FOCUS_END = {
    "end focus session",
    "end the focus session",
    "end my focus session",
    "stop focus session",
    "stop the focus session",
    "stop my focus session",
    "end focus mode",
    "stop focus mode",
    "focus mode off",
}


def fast_call(text: str) -> tuple[str, str] | None:
    """An exact short command or a plain sum (the router's first two stages together)."""
    found = exact_call(text)
    if found is not None:
        return found
    expression = spoken_math(text)  # the raw text: normalizing would drop + and *
    if expression is not None:
        return "calculate", json.dumps({"expression": expression})
    return None


# "Show me how to make this bold in WordPad", "where is the Save button" (ADR-180).
_APP = r"(?:the )?(?P<app>[\w.+#-]+(?: [\w.+#-]+)?)"
_HOW = re.compile(rf"(?:show|teach) me (?:how to|how i can|how you) (?P<task>.+) in {_APP}")
_WHERE = re.compile(
    r"(?:(?:show me |tell me )?where(?:'s| is)?|point (?:at|to)|circle) (?:the )?(?P<task>.+?) "
    rf"(?:button|menu|tab|icon|check ?box)(?: is)?(?: (?:in|on) {_APP})?"
)
_HERE = ("this app", "this window", "here", "this", "this page")


def teach_call(phrase: str) -> tuple[str, dict[str, object]] | None:
    """What you want to do yourself, and only need to be shown. With "how to", an app has to be
    named: how to tie a tie is a question for somebody else."""
    how, where = _HOW.fullmatch(phrase), _WHERE.fullmatch(phrase)
    match = how or where
    if match is None:
        return None
    app = match["app"] or "front"
    return "show_me_how", {
        "app": "front" if app in _HERE else app,
        "task": match["task"],
        "only_point": how is None,
    }


def exact_call(text: str) -> tuple[str, str] | None:
    """The tool name and JSON arguments for an exact short command, or None."""
    # Checked before the trailing "jarvis" is dropped, since there it is the object.
    whole = normalize(polite_start(strip_wake_word(text))).removesuffix(" please")
    if whole.removesuffix(" now") in OPEN_CHAT:
        return "open_chat", "{}"
    phrase = plain(text)
    if phrase in MEDIA:
        return "media_control", json.dumps({"action": MEDIA[phrase]})
    if phrase in NOW_PLAYING:
        return "now_playing", "{}"
    if phrase in BRIEFING:
        return "briefing", "{}"
    if phrase in HANDS_FREE_ON or phrase in HANDS_FREE_OFF:
        return "hands_free", json.dumps({"on": phrase in HANDS_FREE_ON})
    if phrase in LEARN_VOICE:
        return "learn_my_voice", "{}"
    if phrase in FORGET_VOICE:
        return "forget_my_voice", "{}"
    if phrase in HINDI_ON or phrase in HINDI_OFF:
        return "understand_hindi", json.dumps({"on": phrase in HINDI_ON})
    if phrase in EAR_ON or phrase in EAR_OFF:
        return "hear_better", json.dumps({"on": phrase in EAR_ON})
    if phrase in LINK_PHONE or phrase in PHONES_LINKED:
        return "link_phone" if phrase in LINK_PHONE else "linked_phones", "{}"
    if phrase in UNLINK_PHONE:
        return "unlink_phone", "{}"
    if phrase in UPDATE_NOW or phrase in UPDATE_THERE:
        return "update_jarvis" if phrase in UPDATE_NOW else "check_for_update", "{}"
    if phrase in SHOW_AROUND or phrase in WHAT_YOU_CAN:
        return "show_around", json.dumps({"hello": phrase in SHOW_AROUND})
    if phrase in TASKS:
        return "list_tasks", "{}"
    if phrase in STOP_ALL:
        return "stop_task", json.dumps({"which": "all"})
    stop = STOP_ONE.fullmatch(phrase)
    if stop is not None:
        return "stop_task", json.dumps({"which": "".join(stop.groups(""))})
    if phrase in IMPROVE_PROMPT:
        return "improve_prompt", "{}"
    if phrase in NOTES_START:
        return "start_notes", "{}"
    if phrase in NOTES_STOP:
        return "stop_notes", "{}"
    if phrase in HANG_UP:
        return "hang_up", "{}"
    if phrase in RING_PHONE:
        return "ring_phone", "{}"
    if phrase in FOCUS_START:
        return "focus_start", "{}"
    if phrase in FOCUS_END:
        return "focus_end", "{}"
    return None
