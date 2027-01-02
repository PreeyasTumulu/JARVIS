"""When a tool has said it, the model need not say it again (ADR-198).

Every tool brings its own sentence: "Timer set for ten minutes.". Without this, the model read
that and turned it into other words, which is two to four seconds more on a laptop. So a turn of
the model ends with the tool's sentence when nothing is left to do and nothing to judge.

What only looks something up is not here. You may have asked for one thing in it ("when is my next
meeting?"), and to find that is the model's work. Nor is what may be a step on the way, such as a
click or a key.
"""

from __future__ import annotations

import re

from jarvis.core.executor import CallOutcome, Decision
from jarvis.core.joined import asks, cuts, swallowed

_YOUR_NO = (Decision.DENIED, Decision.TIMEOUT)
# Done is done: who asks for one of these wants nothing but that.
DOES = frozenset(
    {
        "add_sheet_row", "arrange_window", "call_contact", "cancel_reminder", "claude_stop",
        "clipboard_forget", "clipboard_restore", "close_app", "docker_start", "docker_stop",
        "docker_up", "empty_recycle_bin", "end_mode", "focus_end", "focus_start", "forget",
        "forget_history", "forget_my_voice", "git_commit", "git_push", "hands_free", "hang_up",
        "keep_awake", "learn_my_voice", "link_phone", "lock_screen", "make_folder",
        "media_control", "move_files", "notify_phone", "operate_app", "play_spotify",
        "play_youtube", "power", "remember", "rename_file", "reply_email", "rewrite_selection",
        "ring_phone", "save_email_address", "save_event", "schedule_app", "screenshot",
        "send_email", "send_to_phone", "send_whatsapp", "set_brightness", "set_control",
        "set_microphone", "set_reminder", "set_theme", "set_timer", "set_volume", "set_wireless",
        "sheet_chart", "sheet_highlight", "sheet_sort", "show_around", "show_lyrics",
        "show_me_how", "sort_files", "start_mode", "start_notes", "stop_notes", "stop_task",
        "take_note", "take_photo", "understand_hindi", "hear_better", "undo_files", "undo_sheet",
        "unlink_phone", "update_jarvis", "video_control", "whatsapp_learn_names",
        "whatsapp_reply", "work_across_apps",
    }
)  # fmt: skip
# These may be a step on the way ("play my song": Spotify is opened first), unless to open it is
# all that you asked for.
OPENS = frozenset(
    {
        "browser_tab", "claude_open", "focus_app", "open_app", "open_chat", "open_file",
        "open_notes", "open_settings", "open_url", "search_here", "search_site", "vscode_open",
        "whatsapp_open",
    }
)  # fmt: skip
_POLITE = r"^(?:(?:hey|hi|ok|okay|so|now|please|jarvis|just|can you|could you|would you|will you|i want you to|i need you to|let's|lets)[\s,]+)*"  # noqa: E501
_OPEN_IT = re.compile(
    _POLITE + r"(?:open|launch|start|show|go(?: back)? to|switch(?: back)? to|bring up|pull up|"
    r"take me (?:back )?to|search|look up|find)\b",
    re.I,
)
# What you want of it is more than to have it done.
_JUDGE = re.compile(
    r"^(?:is|are|am|was|were|do|does|did|has|have|what|which|who|whose|when|where|why|how)\b|"
    r"\b(?:cheapest|best|highest|lowest|newest|latest|which|compare|summari[sz]e|sum up|"
    r"explain|why|whether|if|unless|until|tell me (?:what|if|how|when|who|which|about)|"
    r"let me know|read (?:it|them|me)|how (?:many|much))\b",
    re.I,
)


def said_it_all(request: str, done: list[CallOutcome]) -> bool:
    """Whether what the model's calls said is the whole answer to the request."""
    if not done:
        return False
    for one in done:
        if one.decision in _YOUR_NO:
            continue  # "Okay, I won't."
        if not one.result.ok or not one.result.speech or one.result.hint:
            return False  # it went wrong, or the tool leaves the words to the model
    opened = _OPEN_IT.match(request) is not None and _JUDGE.search(request) is None
    names = [one.call.name for one in done]
    if not all(name in DOES or (name in OPENS and opened) for name in names):
        return False
    if re.match(_POLITE + r"(?:how|what|why|when|where|who|which)\b", request, re.I):
        return "show_me_how" in names  # a question, and a deed is no answer to one
    return len(done) > _more(request, done)


def _more(request: str, done: list[CallOutcome]) -> int:
    """How many requests come after the first one. An "and" inside your own words, such as those
    of a message, is none."""
    texts = [one.args or {} for one in done]
    found = 0
    for cut in cuts(request):
        if any(swallowed(cut, args) for args in texts):
            continue
        found += not cut.comma or (asks(cut.left) and asks(cut.right))
    return found
