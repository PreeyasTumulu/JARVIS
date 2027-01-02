"""Send the model only the tool groups a request is about.

An 8B model picks the right tool far less often when it sees every tool at once (see
docs/benchmarks). Cheap keyword matching on the request selects one or more groups; a request
that matches nothing gets every tool, so routing can narrow the choice but never hide a tool
the model might need for an unusual request. The executor still accepts any registered tool.

Fallback groups (plain question words) only count when no specific group matched, so "what's
the weather" sees the weather tool rather than web search as well.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from jarvis.tools.registry import Registry, Tool

# Every reply is spoken anyway, so `speak` is offered only to somebody who asks for it. A small
# model given it for a joke told the joke twice, the second time in its own words (ADR-191).
ALWAYS = ("ask_user",)
# When neither keywords nor meaning point anywhere. One or two tools of each everyday kind, and
# not everything: a hundred schemas are about 11,000 tokens, more than the model can read at all
# (8,192), so Ollama cut the list and the model chose from what was left (ADR-123).
GENERAL = (
    "web_search",
    "open_app",
    "media_control",
    "set_volume",
    "weather",
    "set_reminder",
    "calendar_events",
    "read_notifications",
    "read_mail",
    "send_whatsapp",
    "find_file",
    "look_at_screen",
    "remember",
    "recall",
)
MAX_RECENT = 8  # of the request before this one: "yes", "the second one", "make it ten"
MAX_ALIKE = 5  # and up to this many whose own description shares words with the request
SMALL_TALK = re.compile(
    r"^(?:(?:hi|hello|hey|yo|good (?:morning|afternoon|evening|night))(?: there| jarvis)*"
    r"|(?:thanks|thank you|cheers|well done|good job)\b.{0,30}"
    r"|how are you\b.{0,20}|who are you|what can you do\b.{0,20}"
    r"|(?:tell|give|say) (?:me )?.{0,20}\b(?:joke|riddle|fun fact|story|poem)\b.{0,40}"
    r"|(?:bye|goodbye|see you)\b.{0,20})[\s.!?]*$"
)
# Words, languages, and made-up texts: the model knows or writes them, and no tool helps. Offered
# tools, Hermes looked for photosynthesis among the files. Not for what has to go somewhere.
_NOT_THIS = r"(?!(?:this|that|it|these|those|he|she|they|you|your|my|the error|the message)\b)"
_LANGUAGE = (
    r"(?:hindi|telugu|tamil|kannada|malayalam|marathi|bengali|gujarati|punjabi|urdu|odia|sanskrit|"
    r"nepali|english|french|german|spanish|italian|portuguese|japanese|korean|chinese|mandarin|"
    r"arabic|russian|dutch|latin|greek|turkish|polish|swedish|thai|vietnamese|indonesian|hebrew)"
)
WORDS_ONLY = re.compile(
    r"^(?:(?:please|jarvis|can you|could you|would you),? )*(?:"
    rf"define (?:the word )?{_NOT_THIS}(?!an? new\b)[\w' -]{{2,60}}"
    rf"|what (?:does|do|did) (?:the (?:word|term|phrase) )?{_NOT_THIS}[\w' -]{{2,60}} (?:mean|"
    rf"stand "
    r"for)|(?:(?:what's|what is|tell me|give me|find) )?(?:(?:the|an?|another|some|other) )*"
    r"(?:meaning|definition|opposite|synonyms?|antonyms?|plural|past tense|words?|"
    r"capital(?: city)?|"
    rf"full form|chemical (?:symbol|formula)) (?:of|for) {_NOT_THIS}[\w' -]{{2,60}}"
    rf"|how (?:do you|do i|would you|can i|to) (?:say|write|pronounce|ask) .{{2,80}} in {_LANGUAGE}"
    rf"|(?:what's|what is) {_NOT_THIS}.{{2,80}} (?:called )?in {_LANGUAGE}"
    rf"|translate {_NOT_THIS}(?!the )(?!.*[.]\w{{2,4}}\b).{{2,200}} (?:to|into|in) {_LANGUAGE}"
    r"|(?:write|compose|make up|give|tell|recite|say|sing)(?: me| us)? (?:an?|another|some|one)"
    r"(?: (?:short|long|funny|sad|nice|little|good|scary|new|bedtime|love|birthday|romantic|"
    r"two line|"
    r"four line|random|quick|silly))* (?:poem|haiku|limerick|rhyme|song|rap|story|joke|riddle|"
    r"quote|"
    r"tongue twister|slogan|fact|fun fact|compliment|wish|caption)s?"
    r"(?: (?!.*\b(?:and (?:then )?(?:send|save|put|type|paste|email|message|post)|in (?:notepad|"
    r"word|"
    r"whatsapp|excel|a file|google docs))\b).{2,160})?"
    r")[\s.!?]*$"
)
# A question about the user's own past requests: only recall, or an 8B model reaches for the
# topic's tool instead ("when did I last ask about the weather" called weather).
PAST_REQUEST = re.compile(
    r"\b(what|when|which) did i (last )?(ask|say|tell|search|look up|request|check)\b"
    r"|\bwhen did i last\b|\bdid i (ever )?(ask|tell) you\b"
    r"|\bi asked (you )?(about|earlier|before)\b"
    r"|\b(earlier|before|previously) i asked\b|\bquestion (i asked|earlier|before)\b"
)
# Deleting past requests: only forget_history, or the words above would offer recall instead.
FORGET_PAST = re.compile(
    r"\b(forget|delete|clear|erase|wipe|remove)\b.*"
    r"\b(history|commands?|requests?|what i (asked|said|told)|i asked|i said)\b"
)
# A focus session, not the focus_app tool that the word "focus" would otherwise offer.
# Notes the notetaker wrote. "Open my meeting notes from yesterday" also sounds like an app, a
# calendar, and a memory, and none of them is meant.
MEETING_NOTES = re.compile(
    r"\b(meeting notes|action items?|minutes of|notes (from|of) (the|my|our|that|this|last|"
    r"yesterday'?s?) (\w+ )?(meeting|call))\b"
)
FOCUS_SESSION = re.compile(
    r"\bfocus (session|mode|time|timer)\b|\bpomodoro\b|\bdeep work\b|\bstop focusing\b"
    r"|\bend (my |the )?focus\b"
)


# A request to change the text the user selected: "make this shorter", "fix the grammar here",
# "translate this to hindi", "rewrite the selected text more formally" (ADR-108).
# The routing group offers the tool for these; the router's template stage (core/pipeline.py)
# skips the agent model only for the stricter SELECTION_EDIT_COMMAND.
EDIT_SELECTION = re.compile(
    r"^(?:please |can you |could you )?(?:make|rewrite|rephrase|reword|shorten|lengthen|expand|"
    r"fix|correct|proofread|polish|improve|simplify|translate|summari[sz]e|tidy up|clean up)\b"
    r".*\b(?:this|that|it|these lines|the selection|the selected text|what i selected|"
    r"selected text|highlighted text)\b"
    r"|\b(?:the selection|the selected text|selected text|what i selected|highlighted text)\b"
    r"|\b(?:fix|correct) the (?:grammar|spelling|typos?|punctuation)\b"
)
_TARGET = r"(?:this|that|it|the selection|the selected text|what i selected|the highlighted text)"
SELECTION_EDIT_COMMAND = re.compile(
    rf"^(?:please )?(?:"
    rf"(?:rewrite|rephrase|reword|shorten|proofread|polish|simplify|translate) {_TARGET}\b.*"
    rf"|(?:fix|correct) the (?:grammar|spelling|typos?|punctuation)(?: (?:in|of) {_TARGET})?.*"
    rf"|(?:fix|correct|tidy up|clean up) {_TARGET}\b.*"
    rf"|make {_TARGET} (?:shorter|longer|simpler|clearer|more \w+|less \w+|sound \w+|"
    rf"(?:a bit |a little )?(?:formal|polite|friendly|friendlier|professional|casual|concise|"
    rf"crisp|punchy|nicer|better))\b.*"
    rf")$"
)

# Tabs of the browser. Offered open_app and focus_app as well, Hermes switched to Brave three times
# and called that a new tab (2026-12-28). "Press tab" is a key.
TABS = re.compile(
    r"\b(?:new|another|next|previous|closed|current|blank|empty|browser) tabs?\b"
    r"|\b(?:open|close|reopen|add|create)\b[^.]{0,30}\btabs?\b"
    r"|\b(?:go|switch|jump|change|move|find|show|bring)\b[^.]{0,40}\btab\b"
)
OTHER_TABS = re.compile(r"\b(?:sheets?|excel|spreadsheet|notepad|terminal|explorer|code|editor)\b")

# Several steps inside one app: "in notepad, clear everything and write a shopping list". Offered
# the single-step tools too, Hermes typed into the window and said it had cleared it (ADR-125).
_EDIT = (
    r"(?:clear|erase|delete|remove|replace|write|type|add|insert|draw|change|set|make|create|"
    r"resize|select|paste|turn|switch|click|fill|format|rename|save)"
)
_APP = (
    r"(?:the )?(?!(?:my|our|this|that|a|an|one|short|detail|english|hindi|telugu)\b)"
    r"[a-z]\w*(?: \w+)?"
)
# What is done in a window that is named first. "Open the report in Word" is not, so not above.
_IN_WINDOW = (
    rf"(?:{_EDIT}|choose|pick|open|go to|press|drag|tick|untick|check|uncheck|enable|disable|"
    r"right[ -]?click|double[ -]?click|mark)"
)
STEPS_IN_APP = re.compile(
    rf"^(?:please )?in {_APP},? {_IN_WINDOW}\b.+\b(?:and|then) (?:then )?{_IN_WINDOW}\b"
    rf"|^(?:please )?in {_APP},? {_IN_WINDOW}\b.+\bin the [a-z]+ menu\b"
    rf"|^(?:please )?{_EDIT}\b.+ in {_APP},? (?:and|then) (?:then )?{_EDIT}\b"
)
# One step in a named window that no rule could read ("in Practice, save the work address").
STEP_IN_APP = re.compile(
    rf"^(?:please )?in {_APP},? (?:save|choose|pick|select|turn|switch|set|change|press|drag|tick|"
    r"untick|check|uncheck|enable|disable|go to|mark|right[ -]?click|double[ -]?click)\b"
)
_TASK_IN_APP = re.compile(
    rf"^(?:please )?in (?P<app>{_APP}),? (?P<task>(?:save|{_IN_WINDOW})\b.+)$", re.I
)
# The app at the end, after a part of it: "jot down buy stamps on the Notes tab of Practice".
_TASK_ON_A_TAB = re.compile(
    rf"^(?:please )?(?P<task>.+ (?:on|in|from) the [\w ]{{1,30}}? (?:tab|menu)) (?:of|in) "
    rf"(?P<app>{_APP})[.!]?$",
    re.I,
)
# Parts of the app itself: "the Notes tab" is not your notes, and page margins are no web page.
_ITS_OWN = re.compile(
    r"\bthe \w+ (?:tab|menu)\b"
    r"|\bpage (?:margins?|numbers?|layout|setup|size|orientation|breaks?|borders?)\b"
)
# In a terminal there is only operate_app's refusal, which says why; not a file search instead.
IN_TERMINAL = re.compile(
    rf"^(?:please )?in (?:the |a )?(?:windows )?(?:terminal|powershell|command prompt),? {_EDIT}\b"
)
# Groups whose own tools do the work better, or whose words mean that no app window is meant.
_NOT_AN_APP = {
    "sheets", "tables", "calendar", "git", "docker", "claude", "sites", "browser", "web", "mail",
    "messaging", "clipboard", "time", "memory", "meetings", "notes",
}  # fmt: skip

# "Read my notifications, then search the web for what they mention": the second part needs what
# the first finds. Offered both at once, Hermes searched for nothing before it had read anything.
_THEN = re.compile(r"^(.+?)(?:,? and|,)? then (.+)$")
_REFERS_BACK = re.compile(r"\b(they|them|their|it|its|that|this|those|these|he|she|him|her)\b")
_LOOKS = {"notifications", "mail", "calendar", "clipboard", "screen", "notes", "news"}


def step_in_app(text: str) -> bool:
    lowered = " ".join(text.casefold().split())
    return bool(STEP_IN_APP.search(lowered)) and not _elsewhere(lowered)


def task_in_app(text: str) -> tuple[str, str] | None:
    """The app and the work, when both are said: "in notepad, replace cat with dog and save" needs
    no model to choose the tool, and the tool's own words are the answer (ADR-155)."""
    said = " ".join(text.split())
    if IN_TERMINAL.search(said.casefold()):
        return None
    match = _TASK_ON_A_TAB.match(said)
    if match is None and (steps_in_app(said) or step_in_app(said)):
        match = _TASK_IN_APP.match(said)
    return (match["app"], match["task"]) if match else None


def _elsewhere(lowered: str) -> bool:
    """Whether other tools do this work."""
    return bool(_NOT_AN_APP & set(matched_groups(_ITS_OWN.sub("", lowered))))


def look_first(text: str) -> tuple[str, str] | None:
    """Both parts of a request whose second part needs what the first one finds, else None."""
    match = _THEN.match(" ".join(text.casefold().split()))
    if match is None or not _REFERS_BACK.search(match[2]):
        return None
    return (match[1], match[2]) if _LOOKS & set(matched_groups(match[1])) else None


def steps_in_app(text: str) -> bool:
    """True for work inside one app that takes several steps, or any work in a terminal."""
    lowered = " ".join(text.casefold().split())
    if IN_TERMINAL.search(lowered):
        return True
    return bool(STEPS_IN_APP.search(lowered)) and not _elsewhere(lowered)


@dataclass(frozen=True)
class Group:
    tools: tuple[str, ...]
    pattern: re.Pattern[str]
    fallback: bool = False


GROUPS: dict[str, Group] = {
    "apps": Group(
        ("open_app", "focus_app", "close_app", "schedule_app", "open_chat"),
        re.compile(
            r"\b(open|launch|start|run|close|quit|exit|switch|focus|bring up|go to|app|apps|"
            r"application|window)\b"
        ),
    ),
    "notes": Group(
        ("take_note", "read_notes", "open_notes"),
        re.compile(r"\b(note|notes|noted|jot|write (it |that |this )?down)\b"),
    ),
    "files": Group(
        ("find_file", "open_file", "read_file", "get_selected_file", "vscode_open"),
        re.compile(
            r"\b(file|files|document|documents|doc|docs|folder|pdf|resume|cv|readme|notes?|"
            r"report|invoice|this|selected|read|project|downloads|desktop|vs ?code|code)\b"
            r"|\.\w{2,4}\b"
        ),
    ),
    "filing": Group(
        ("move_files", "rename_file", "make_folder", "sort_files", "undo_files", "find_file"),
        re.compile(
            r"\brename\b|\b(new|make|create|add) (me )?(an? |another )?(new )?(folder|directory)\b|"
            r"\b(move|put|sort|tidy|organi[sz]e|group|clean up|file away|archive)\b.*"
            r"\b(files?|folders?|pdfs?|documents?|downloads|desktop|pictures|photos|screenshots?|"
            r"videos|resume|cv|invoices?|selected)\b|\.\w{2,4}\b.*\b(to|into) \w|"
            r"\bput (the files|them|everything) back\b|"
            # The other way round: "my downloads folder is a mess, tidy it up".
            r"\b(files?|folders?|pdfs?|documents?|downloads|desktop|pictures|photos|"
            r"screenshots?)\b.*\b(tidy|organi[sz]e|group|clean|move|rename) "
            r"(it|them|these|those|everything|all)\b|"
            r"\bin(to)? (a|one|another) (new )?folder\b|"
            r"\b(give|call) .*\b(file|folder|document|resume|cv)\b.* (the|a) (new )?name\b"
        ),
    ),
    "link": Group(
        ("link_phone", "linked_phones", "unlink_phone"),
        re.compile(
            r"\b(?:link|pair|unlink|unpair|linked|paired)\b.*\bphones?\b|\bphones?\b.*\blinked\b"
        ),
    ),
    "phone": Group(
        ("ring_phone", "notify_phone", "send_to_phone"),
        re.compile(
            r"\b(my phone|my mobile|the phone|to (my )?phone|on (my )?phone|ring me|"
            r"find my phone|notify me|ping me|alert me)\b"
        ),
    ),
    "git": Group(
        ("git_changes", "git_commit", "git_push"),
        re.compile(r"\b(git|commit|commits|push|pushed|repo|repository|branch|diff|changes)\b"),
    ),
    "ssh": Group(
        ("ssh_connect",),
        re.compile(r"\b(ssh|server|servers|vps|raspberry|pi)\b|\bconnect (to|into)\b"),
    ),
    "music": Group(
        ("play_spotify", "media_control", "now_playing"),
        re.compile(r"\b(spotify|song|songs|album|playlist|music|play)\b"),
    ),
    "videos": Group(
        ("play_youtube", "video_control", "media_control", "search_site"),
        re.compile(
            r"\b(youtube|yt|videos?|clips?|captions?|subtitles?|rewind|fast ?forward|full ?screen|"
            r"playback|theat(er|re) mode|(double|half|normal) speed|"
            r"(skip|go|jump) (ahead|forward|back) \w+ (seconds?|minutes?))\b"
        ),
    ),
    "docker": Group(
        (
            "docker_list",
            "docker_logs",
            "docker_start",
            "docker_stop",
            "docker_up",
            "docker_run_code",
            "open_app",
        ),
        re.compile(r"\b(docker|containers?|compose|postgres|redis|mongo|mysql|nginx|images?)\b"),
    ),
    "claude": Group(
        (
            "claude_app",
            "claude_chat",
            "claude_new",
            "claude_open",
            "claude_sessions",
            "claude_ask",
            "claude_stop",
            "docker_run_code",
        ),
        re.compile(
            r"\bclaude\b|\b(?:chat|code|cowork) mode\b|\bremote control\b|\bactivity panel\b|"
            r"\b(?:weekly|hour) limit\b|\busage (?:is |do i have )?left\b"
        ),
    ),
    "web": Group(
        ("web_search", "open_url", "fetch_page"),
        re.compile(
            r"\b(search|look up|lookup|google|news|latest|website|site|web|page|article|link|"
            r"url|summari[sz]e|wiki\w*|browser)\b|https?://|\.(com|org|net|io|dev|in)\b"
        ),
    ),
    "math": Group(
        ("calculate", "calculator_show"),
        re.compile(
            r"\b(calculate|compute|plus|minus|times|multiplied|divided|percent|percentage|"
            r"square root|squared|cubed|sum of|tip on|average of|calculator)\b"
            r"|\d\s*[-+*/x^%]\s*\d"
        ),
    ),
    "sheets": Group(
        ("add_sheet_row", "find_file"),
        re.compile(r"\b(sheets?|spreadsheets?|excel|xlsx|csv|workbook|rows?|columns?|budget)\b"),
    ),
    "tables": Group(
        ("sheet_total", "sheet_sort", "sheet_highlight", "sheet_chart", "undo_sheet"),
        re.compile(
            r"\b(sheets?|spreadsheets?|excel|xlsx|csv|workbook|rows?|columns?|pivot|"
            r"(pie|bar|line|column) (chart|graph)|charts?|duplicates)\b"
        ),
    ),
    "market": Group(
        ("market_data", "crypto_price", "convert_currency"),
        re.compile(
            r"\b(stocks?|shares?|market|trading|traded|price|prices|worth|ticker|nifty|sensex|"
            r"nasdaq|dow|s ?& ?p|index|crypto\w*|bitcoin|btc|ethereum|eth|coins?|dogecoin|"
            r"solana|currency|currencies|convert|exchange rate|dollars?|rupees?|euros?|pounds?|"
            r"yen|usd|inr|eur|gbp)\b"
        ),
    ),
    "weather": Group(
        ("weather",),
        re.compile(
            r"\b(weather|temperature|forecast|rain\w*|sunny|cloudy|humid\w*|snow\w*|umbrella|"
            r"windy|degrees|hot|cold)\b"
        ),
    ),
    "system": Group(
        (
            "set_volume",
            "set_brightness",
            "lock_screen",
            "screenshot",
        ),
        re.compile(
            r"\b(volume|louder|quieter|softer|mute|unmute|sound|audio|speakers?|brightness|"
            r"brighter|dimmer|dim|screen|display|lock|screenshot|screen ?shot)\b"
        ),
    ),
    "switches": Group(
        ("set_wireless", "set_microphone", "take_photo", "open_settings"),
        re.compile(
            r"\b(blue ?tooth|wi[- ]?fi|wlan|(?:un ?)?mute (?:me|my mic\w*|the mic\w*)|"
            r"mic(?:rophone)? (?:on|off)|(?:my|the) mic(?:rophone)?|selfie|camera|webcam|"
            r"take (?:a|my|another) (?:photo|picture))\b"
        ),
    ),
    "writing": Group(
        ("rewrite_selection", "improve_prompt"),
        re.compile(EDIT_SELECTION.pattern + r"|\b(?:my|this|the) prompt\b"),
    ),
    "listening": Group(
        (
            "hands_free",
            "learn_my_voice",
            "forget_my_voice",
            "understand_hindi",
            "hear_better",
            "show_around",
        ),
        re.compile(
            r"\bshow me around\b|\bintroduce yourself\b|\bwhat (?:else )?can (?:you do|i say)\b|"
            r"\bhands[ -]?free\b|\b(?:start|stop|keep) listening\b|\bmy voice\b|"
            r"\b(?:understand|understanding|learn|speak|listen to) (?:hindi|hinglish)\b"
        ),
    ),
    "version": Group(
        ("check_for_update", "update_jarvis"),
        re.compile(r"\b(?:update (?:yourself|jarvis)|up to date|which version)\b"),
    ),
    "teach": Group(
        ("show_me_how",),
        re.compile(r"\b(?:show|teach|walk) me (?:how|through)\b|\bpoint (?:at|to)\b"),
    ),
    "tasks": Group(
        ("list_tasks", "stop_task"),
        re.compile(r"\bin the background\b|\bbackground tasks?\b|\byou (?:still )?working on\b"),
    ),
    "windows": Group(
        ("arrange_window", "focus_app"),
        re.compile(
            r"\b(minimi[sz]e|maximi[sz]e|full ?screen|(show|see) (me )?(the |my )?desktop|snap|"
            r"(to|on|onto) the (left|right|top|bottom)|(other|second|next) (screen|monitor)|"
            r"(left|right|top|bottom) half|side by side)\b"
        ),
    ),
    "units": Group(
        ("convert_units",),
        re.compile(
            r"\b(convert|celsius|fahrenheit|kelvin|(kilo|centi|milli)?met(er|re)s?|km|cm|mm|"
            r"inch(es)?|foot|feet|yards?|miles?|(kilo|milli)?grams?|kilos?|kg|pounds?|lbs?|ounces?|"
            r"(milli)?lit(er|re)s?|gallons?|acres?|hectares?|(square|sq) \w+|mph|kmph|"
            r"(mega|giga|tera)bytes?|[mgt]b)\b"
        ),
    ),
    "recycle bin": Group(("empty_recycle_bin",), re.compile(r"\b(recycl(e|ing) bin|trash)\b")),
    "pc": Group(
        ("pc_status", "set_theme", "keep_awake", "open_settings", "power"),
        re.compile(
            r"\b(battery|charg(e|ing)|cpu|processor|ram|memory usage|disk( space)?|storage|"
            r"(dark|light) (mode|theme)|theme|awake|(go to |from )sleep\w*|sleep|restart|reboot|"
            r"shut ?down|(turn|switch|power) off (the |my )?(pc|laptop|computer)|\w+ settings|"
            r"(sign|log) (me )?(out|off))\b"
        ),
    ),
    "modes": Group(
        ("start_mode", "end_mode"),
        re.compile(
            r"\b(?!(?:dark|light|focus|airplane|dnd)\b)\w+ mode\b|\bmodes\b"
            r"|\bdone (studying|gaming|working)\b"
        ),
    ),
    "clipboard": Group(
        (
            "clipboard_read",
            "clipboard_write",
            "clipboard_history",
            "clipboard_restore",
            "clipboard_forget",
        ),
        re.compile(r"\b(clipboard|copy|copied|paste)\b"),
    ),
    "time": Group(
        ("set_timer", "set_reminder", "list_reminders", "cancel_reminder", "schedule_app"),
        re.compile(
            r"\b(remind\w*|timers?|alarms?|wake me|snooze|countdown|schedul\w*|cancel)\b"
            r"|\bin \d+(\.\d+)? ?(seconds?|secs?|minutes?|mins?|hours?|hrs?)\b"
            r"|\bat \d{1,2}(:\d{2})? ?(am|pm)?\b"
        ),
    ),
    "news": Group(
        ("ai_news", "web_search"),
        re.compile(
            r"\b(news|headlines|what's new in (ai|tech)|whats new in (ai|tech)|tech (news|stories)"
            r"|ai (news|stories)|digest)\b"
        ),
    ),
    "screen": Group(
        ("look_at_screen", "read_screen", "read_window_text"),
        re.compile(
            r"\b(on (my|the) screen|read (the|my) screen|what('s| is) on (my |the )?screen|"
            r"screen says|my screen|looking at|this error|this window|this page|screenshot)\b"
        ),
    ),
    "ui": Group(
        (
            "type_text",
            "click",
            "press_keys",
            "scroll",
            "read_window_text",
            "open_app",
            "set_control",
            "drag",
        ),
        re.compile(
            r"\b(type|typing|write|click|tap|press|hit|keys?|shortcut|ctrl|control|alt|button|"
            r"drag|tick|untick|uncheck|check ?box|drop-?down|"
            r"scroll\w*|"
            r"menu|window says|what does .{1,40}? say|read (the |that )?.{0,30}window|in notepad|"
            r"into notepad)\b"
        ),
    ),
    "operate": Group(
        ("operate_app", "open_app", "click", "type_text", "set_control"),
        re.compile(
            r"\b(operate|take over|work in|do (it|this|that) for me|step by step|"
            r"(fill|choose|select|tick|turn|switch|add|set|change) .{0,60}(on|in) this "
            r"(page|form|window|site)|"
            r"(turn|switch) (on|off) .{2,40} in \w+|in (the )?settings|"
            r"in \w+( \w+)?,? (make|change|set|create|add|find|resize|draw|insert|turn|switch|"
            r"clear|erase|delete|remove|replace))\b"
        ),
    ),
    "sites": Group(
        ("search_site", "search_here", "open_url", "browser_open"),
        re.compile(
            r"\b(youtube|yt|wikipedia|wiki|amazon|flipkart|github|reddit|google maps|maps|"
            r"stack ?overflow|spotify|twitter|linkedin|imdb|netflix|pypi|npm|hugging ?face|"
            r"swiggy|zomato|duckduckgo)\b"
        ),
    ),
    "browser": Group(
        ("browser_open", "browser_read", "browser_click", "browser_type", "web_search"),
        re.compile(
            r"\b(fill|form|sign up|add to cart|cart|checkout|book|log ?in to|"
            r"in (the|your|jarvis'?s?) browser|on (the )?(site|website|page)|"
            r"search (it|on|for .+ on) \w*)\b"  # site names are the "sites" group
        ),
    ),
    "names": Group(
        ("whatsapp_learn_names",),
        re.compile(r"\blearn\b.*\b(names?|chats?|contacts?)\b"),
    ),
    "messaging": Group(
        ("send_whatsapp", "whatsapp_reply", "whatsapp_open", "whatsapp_read"),
        re.compile(
            r"\b(whats ?app|chats?|message|messages|msg|text \w+ (that|saying)|tell \w+ (that|to)|"
            r"let \w+ know|send .+ to \w+|reply to(?! .*\be-?mails?\b))\b"
        ),
    ),
    "calls": Group(
        ("call_contact", "hang_up"),
        re.compile(r"\b(call|phone|dial|ring|hang up)\b(?! (me|him|her|them) (back|later))"),
    ),
    "notifications": Group(
        ("read_notifications",),
        re.compile(
            r"\b(notifications?|alerts?|unread|new (\w+ )?messages?|"
            r"any (new )?(\w+ )?(messages?|texts?)|"
            r"anything (new )?from|messages? from|did (anyone|anybody|somebody|\w+) "
            r"(message|text|write|reply|call)|(reach|contact|get hold of) me|"
            r"what did \w+ (say|send|write))\b"
        ),
    ),
    "media": Group(
        ("media_control", "now_playing", "set_volume", "show_lyrics"),
        re.compile(
            r"\b(music|songs?|tracks?|playing|playlist|pause|paused|resume|unpause|play|skip|"
            r"podcast|playback|spotify|album|artist|who sings|lyrics)\b"
        ),
    ),
    "mail": Group(
        (
            "read_mail",
            "read_email",
            "reply_email",
            "write_email",
            "send_email",
            "save_email_address",
        ),
        re.compile(r"\b(e-?mails?|mails?|inbox|gmail|outlook|repl(y|ies)|respond|newsletters?)\b"),
    ),
    "calendar": Group(
        ("calendar_events", "add_event", "move_event", "save_event"),
        re.compile(
            r"\b(calendar|schedule|reschedule|postpone|agenda|appointments?|busy|am i free|"
            r"free (today|tomorrow|on|this|next|at)|what('s| is|s) on(?! (my |the )?screen)|"
            r"plans? (for|today|tomorrow)|lined up|on my plate|booked|"
            r"stand-?up|(my|next|any|first) (meetings?|events?|calls?)|"
            r"(set up|book|plan|arrange|add|put|move|push|shift|save) (an? |the |my |our )?(\w+ )?"
            r"(meeting|event|call|appointment|interview|lunch|dinner|dentist|review)|"
            r"(meetings?|events?) (today|tonight|tomorrow|this|next|on|at))\b"
        ),
    ),
    "meetings": Group(
        ("start_notes", "stop_notes", "meeting_notes", "take_note"),
        re.compile(
            r"\b((take|taking|start|stop|end|finish) (the |some |meeting )?notes|note ?taker|"
            r"meeting notes|notes (from|of|for) (the|my|this|that|yesterday|last)|minutes of|"
            r"action items?|transcri(be|ption|pt)|(in|from) (the|my|that|our) (last |\w+ )?"
            r"(meeting|call)|what (did|was) .+ (decide|decided|say|said) (in|about))\b"
        ),
    ),
    "briefing": Group(
        ("briefing",),
        re.compile(r"\b(brief(ing)?|good morning|my day|daily summary|morning update)\b"),
    ),
    "memory": Group(
        ("remember", "list_memories", "forget", "recall"),
        re.compile(
            r"\b(remember|forget|memory|memories|keep in mind|what do you know about me|"
            r"did i (ask|say|tell|search|message|check|look)|when did i|what did i|"
            r"last (week|month|time)|yesterday|earlier|previously|before now|i asked|"
            r"note that)\b"
        ),
    ),
    "speech": Group(
        ("speak",),
        re.compile(r"\b(say|announce|aloud|out loud|read out|pronounce|repeat after me)\b"),
    ),
    "questions": Group(
        ("web_search", "fetch_page"),
        re.compile(r"\b(who|what|when|where|why|how|score)\b"),
        fallback=True,
    ),
}


def matched_groups(text: str) -> list[str]:
    """Names of the groups a request is about (fallback groups only when nothing else matched)."""
    lowered = text.casefold()
    matched = [name for name, group in GROUPS.items() if group.pattern.search(lowered)]
    specific = [name for name in matched if not GROUPS[name].fallback]
    return specific or matched


def needs_meaning(text: str, registry: Registry) -> bool:
    """True when keywords found nothing specific: no group but the plain question words,
    and no MCP server's keywords. Then semantic routing may help (ADR-063)."""
    lowered = text.casefold()
    if any(tool.route is not None and tool.route.search(lowered) for tool in registry):
        return False
    return not [name for name in matched_groups(text) if not GROUPS[name].fallback]


_WORDS = re.compile(r"[a-z]{4,}")
_COMMON = (
    "about after again also anything back been before could does done down each from have here "
    "into just like make more much need only open over please really should some something that "
    "their them then there these they thing this user want what when where which will with work "
    "would your"
)


def _stems(text: str) -> set[str]:
    common = _COMMON.split()
    return {word[:5] for word in _WORDS.findall(text.casefold()) if word not in common}


def _general(text: str, registry: Registry, recent: Sequence[str]) -> list[Tool]:
    """For a request nothing recognized: no tools for small talk, else the everyday ones, those of
    the request before, and the few whose description is about the same thing."""
    if SMALL_TALK.match(text.strip()):
        return []
    built_in = [tool for tool in registry if tool.route is None]
    said = _stems(text)
    shared = {
        tool.name: said & _stems(f"{tool.name.replace('_', ' ')} {tool.description}")
        for tool in built_in
    }
    # A word that few tools have says more about what is meant.
    common = Counter(stem for stems in shared.values() for stem in stems)
    scores = {name: sum(1 / common[stem] for stem in stems) for name, stems in shared.items()}
    wanted = {*GENERAL, *ALWAYS, *list(dict.fromkeys(recent))[:MAX_RECENT]}
    alike = sorted((name for name in scores if name not in wanted), key=lambda name: -scores[name])
    wanted.update(name for name in alike[:MAX_ALIKE] if scores[name] > 0)
    return [tool for tool in built_in if tool.name in wanted]


def select_tools(
    text: str, registry: Registry, meant: Sequence[str] = (), recent: Sequence[str] = ()
) -> list[Tool]:
    """Tools for a request. MCP tools are offered only when their server's keywords match,
    never as part of "everything", so a big server cannot crowd out the built-in tools.
    `meant` are groups semantic routing found when keywords found none, and `recent` the tools of
    the request before, for a follow-up that has no words of its own."""
    lowered = text.casefold()
    if WORDS_ONLY.match(" ".join(lowered.replace("\u2019", "'").split())):
        return []
    if FOCUS_SESSION.search(lowered):
        wanted = {"focus_start", "focus_end", "focus_status", *ALWAYS}
        return [tool for tool in registry if tool.name in wanted]
    if MEETING_NOTES.search(lowered):
        wanted = {"meeting_notes", "start_notes", "stop_notes", *ALWAYS}
        return [tool for tool in registry if tool.name in wanted]
    if FORGET_PAST.search(lowered) and "clipboard" not in lowered:
        wanted = {"forget_history", *ALWAYS}
        return [tool for tool in registry if tool.name in wanted]
    if PAST_REQUEST.search(lowered):
        wanted = {"recall", "list_memories", *ALWAYS}
        return [tool for tool in registry if tool.name in wanted]
    if TABS.search(lowered) and not OTHER_TABS.search(lowered):
        wanted = {"browser_tab", "open_url", "search_site", *ALWAYS}
        return [tool for tool in registry if tool.name in wanted]
    routed = [tool for tool in registry if tool.route is not None]
    keyed = [tool for tool in routed if tool.route and tool.route.search(lowered)]
    if not keyed and steps_in_app(lowered):
        wanted = {"operate_app", *ALWAYS}
        return [tool for tool in registry if tool.name in wanted]
    if not keyed and step_in_app(lowered):
        wanted = {"operate_app", "open_app", *ALWAYS}
        return [tool for tool in registry if tool.name in wanted]
    matched = [group for group in GROUPS.values() if group.pattern.search(lowered)]
    specific = [group for group in matched if not group.fallback]
    specific += [GROUPS[name] for name in meant if name in GROUPS]
    chosen = specific or ([] if keyed else matched)
    if not chosen and not keyed:
        return _general(lowered, registry, recent)
    wanted = {name for group in chosen for name in group.tools}
    wanted.update(ALWAYS)
    return [tool for tool in registry if tool.name in wanted and tool.route is None] + keyed
