"""What people say about videos and tabs in their browser: "play the second video", "play lofi on
YouTube", "go back 30 seconds", "go to the Gmail tab", "search for shoes" (ADR-143 to ADR-146).

The rules are those of core/everyday.py: the whole request matches or nothing does, and what comes
out is only a proposed call. Words that could mean something else ("play the second one", "full
screen") count only while YouTube is the window you look at.
"""

from __future__ import annotations

import re

from jarvis.core.amounts import spoken_minutes, spoken_number
from jarvis.core.everyday import BROWSER, Call, search_call
from jarvis.tools.naming import spoken_position
from jarvis.tools.web.addresses import SEARCHED, site_address

_POLITE = r"(?:,? (?:please|for me|now|right now|jarvis))*[\s.!?]*$"
_YT = r"(?:you ?tube|yt)"
_ON_YT = rf"(?:on|in|from) (?:the |my )?{_YT}(?: page| home ?page| app| website)?"
_AND = r"(?:\s*,?\s*(?:and\s+then|and|then)\s+|\s*,\s*)"
_ORDINAL = (
    r"first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th|sixth|6th|seventh|7th|eighth|8th|"
    r"ninth|9th|tenth|10th|last|top|bottom"
)
_NUMBER = r"\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten"
_PLAY = r"(?:play|open|watch|start|put on|click(?: on)?|select|choose|pick)(?: me)?"
_THERE = (
    rf"(?: (?:here|there|{_ON_YT}|(?:on|from|in|of) (?:the|this|that|my|these|those) "
    r"(?:page|screen|list|results?|search results|home ?page|channel)))?"
)

# Playing

_NTH = (
    re.compile(
        rf"^{_PLAY} (?:the )?(?:very )?(?P<n>{_ORDINAL}) (?:{_YT} )?"
        rf"(?P<what>videos?|clip|(?:search )?result|one|recommendation){_THERE}{_POLITE}",
        re.I,
    ),
    re.compile(
        rf"^{_PLAY} (?:the )?(?P<what>video|clip|result|one|number)(?: number| no)? "
        rf"(?P<n>{_NUMBER}){_THERE}{_POLITE}",
        re.I,
    ),
)
_SURELY = {"video", "videos", "clip"}  # "the second one" is a video only on a page of videos
_ABOUT = (
    r"(?:(?:that is |that's |which is )?(?:called|named|titled|about|by|from|of|on)|"
    r"(?:that |which )?(?:says|has|with|where it says|containing|contains)|whose title (?:is|has))"
    r"(?: (?:the )?(?:title|name|words?)(?: (?:of|is|like|has|contains|containing|saying))?)?"
)
_TITLED = re.compile(
    rf"^(?:play|open|watch|start|put on|click(?: on)?|find and play)(?: me)? "
    rf"(?:the |a |that |this |some |any )?(?:{_YT} )?(?P<what>videos?|clip|one) {_ABOUT} "
    rf"(?P<q>.+?)(?: in (?:the|its) (?:title|name))?{_POLITE}",
    re.I,
)
_THE_X_VIDEO = re.compile(
    rf"^(?:play|watch|start|put on|click(?: on)?) (?:the |that )(?P<q>.+?) (?:video|clip)"
    rf"{_THERE}{_POLITE}",
    re.I,
)
_ON = re.compile(
    r"^(?:play|watch|put(?: on)?|start|stream|find and play|look up and play)(?: me)? (?P<q>.+?) "
    rf"{_ON_YT}{_POLITE}",
    re.I,
)
_THERE_PLAY = re.compile(
    rf"^(?:(?:open(?: up)?|go to|launch|start|use|switch to|on|in) )(?:the |my )?{_YT}"
    rf"(?:{_AND}|\s+)(?P<rest>(?:play|watch|put on|start)\b .+?){_POLITE}",
    re.I,
)
_FIND_PLAY = (
    re.compile(
        rf"^(?:search|look on|look up on)(?: on)? {_YT} for (?P<q>.+?){_AND}"
        rf"(?:play|open|watch|start) (?P<which>.+?){_POLITE}",
        re.I,
    ),
    re.compile(
        rf"^(?:search for|search|look up|look for|find) (?P<q>.+?) {_ON_YT}{_AND}"
        rf"(?:play|open|watch|start) (?P<which>.+?){_POLITE}",
        re.I,
    ),
)
_FIND_PLAY_HERE = re.compile(
    rf"^(?:search for|search|look up|look for|find) (?P<q>.+?){_AND}"
    rf"(?:play|watch) (?P<which>.+?){_POLITE}",
    re.I,
)
_WHICH = re.compile(
    rf"^(?:it|that|one|a video|the video|"
    rf"(?:the )?(?P<n>{_ORDINAL})(?: (?:video|result|one|clip))?)$",
    re.I,
)
_ANYTHING = re.compile(rf"^(?:play|watch|put on) (?P<q>.+?){_POLITE}", re.I)
# "Play it", "play the video", "play something": nothing to look for in there.
_NO_NAME = re.compile(
    rf"^(?:(?:it|this|that|these|those|them|something|anything|some|again|more|on|the|a|an|my|"
    rf"next|previous|same|other|video|videos|clip|one|song|songs|music|track|playlist|movie|"
    rf"channel|game|games|{_YT}|{_ORDINAL}|here|there|start|beginning|time)\b\s*)+$",
    re.I,
)
# Your own files and other players.
_ELSEWHERE = re.compile(
    r"\b(?:spotify|vlc|media player|netflix|prime video|hotstar|playlists?|albums?|"
    r"(?:in|from) (?:the )?(?:downloads|documents|desktop|pictures|files)|"
    r"my (?:files?|downloads?|videos?|folders?|documents?|desktop|laptop|pc|computer|gallery)|"
    r"(?:this|the|my) (?:folder|file|recording))\b",
    re.I,
)


def _words(said: str) -> str:
    """What to look for, without the quotation marks that speech recognition likes to add."""
    return re.sub(r"[\"\u201c\u201d]", "", said).strip(" ',.")


def _query(words: str) -> str | None:
    words = _words(re.sub(rf" {_ON_YT}$", "", words.strip(), flags=re.I))
    words = re.sub(r"^(?:some|any) (?=\S)", "", words, flags=re.I)
    return None if not words or _NO_NAME.match(words) or _ELSEWHERE.search(words) else words


def _found(query: str | None, position: int | None = None) -> Call | None:
    if query is None:
        return None
    return "play_youtube", {"query": query, **({"position": position} if position else {})}


def play_call(raw: str, *, youtube: bool) -> Call | None:
    """A video to play. `youtube`: that is the page you look at, so "play lofi" means there, and
    "the second one" is a video."""
    if _ELSEWHERE.search(raw):
        return None
    for shape in _FIND_PLAY if not youtube else (*_FIND_PLAY, _FIND_PLAY_HERE):
        match = shape.match(raw)
        which = _WHICH.match(match["which"]) if match else None
        if match and which:
            return _found(_query(match["q"]), spoken_position(which["n"] or "first"))
    led = _THERE_PLAY.match(raw)
    if led:
        return play_call(led["rest"], youtube=True)
    for shape in _NTH:
        match = shape.match(raw)
        if match:
            if not youtube and match["what"].casefold() not in _SURELY:
                return None
            return "play_youtube", {"position": spoken_position(match["n"])}
    titled = _TITLED.match(raw)
    if titled and (youtube or titled["what"].casefold() != "one"):
        return _found(_query(titled["q"]))
    for shape in (_ON, _THE_X_VIDEO, *((_ANYTHING,) if youtube else ())):
        match = shape.match(raw)
        if match:
            return _found(_query(match["q"]))
    return None


# The player, while YouTube is the window you look at

_IT = r"(?: (?:it|this|the video|this video|video))?"
_AHEAD = (  # "go ahead" is a yes and "go forward" is a page, so those need to say how far
    re.compile(
        rf"^(?:(?:skip|jump|seek){_IT} (?:ahead|forwards?)|fast ?forward){_IT}"
        r"(?: by| about)?(?: (?P<t>.+?))?$"
    ),
    re.compile(rf"^(?:go|move){_IT} (?:ahead|forwards?)(?: by| about)? (?P<t>.+?)$"),
    re.compile(r"^(?:skip|jump|go|move)(?: ahead| forward)? (?P<t>.+?)(?: ahead| forwards?)?$"),
)
_BACK = (
    re.compile(
        rf"^(?:(?:skip|jump|move|seek){_IT} back(?:wards?)?|rewind|go{_IT} backwards?){_IT}"
        r"(?: by| about)?(?: (?P<t>.+?))?$"
    ),
    re.compile(rf"^(?:go|take){_IT} back(?:wards?)?(?: by| about)? (?P<t>.+?)$"),
    re.compile(r"^(?:go|skip|jump) (?P<t>.+?) back(?:wards?)?$"),
)
_A_BIT = {"a bit", "a little", "a little bit", "a few seconds", "some"}
_CAPTIONS = r"(?:the )?(?:captions?|subtitles?|closed captions?)"
_CONTROLS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(pattern), action)
    for pattern, action in (
        (rf"(?:(?:go|make|turn|switch|put|play|open|watch|set|enter|show){_IT}"
         rf"(?: (?:to|in|into|on))? )?full ?screen(?: mode)?{_IT}", "full_screen"),
        (r"(?:exit|leave|close|get out of|come out of|quit|end|stop|turn off) (?:the )?full ?screen"
         rf"(?: mode)?{_IT}", "exit_full_screen"),
        (rf"(?:(?:turn|switch|put) on|show(?: me)?|enable|start) {_CAPTIONS}|"
         rf"(?:(?:turn|switch) )?{_CAPTIONS} on", "captions_on"),
        (rf"(?:(?:turn|switch) off|hide|disable|stop|remove) {_CAPTIONS}|"
         rf"(?:(?:turn|switch) )?{_CAPTIONS} off", "captions_off"),
        (rf"mute (?:the |this )?(?:video|{_YT})", "mute"),
        (rf"unmute (?:the |this )?(?:video|{_YT})", "unmute"),
        (r"(?:(?:go|switch|turn|change)(?: (?:to|on|into))? )?theat(?:er|re) mode", "theater"),
        (r"(?:restart|replay) (?:the |this )?video|"
         r"start (?:the video |this video |this |it )?(?:over|from the (?:start|beginning))|"
         r"play (?:it|this|the video|this video) (?:again|from the (?:start|beginning))|"
         r"go (?:back )?to the (?:start|beginning)(?: of the video)?", "restart"),
        (rf"(?:(?:play|make|go){_IT} )?(?:a (?:little |bit )?(?:bit )?)?faster|speed{_IT} up|"
         r"speed up (?:it|this|the video)", "faster"),
        (rf"(?:(?:play|make|go){_IT} )?(?:a (?:little |bit )?(?:bit )?)?slower|slow{_IT} down|"
         r"slow down (?:it|this|the video)", "slower"),
    )
]  # fmt: skip
_SPEED = re.compile(
    rf"^(?:(?:play|set|make|change|put|watch|run){_IT}(?: (?:at|to|on))? )?"
    r"(?:(?:the )?(?:playback )?speed (?:at |to )?)?(?P<n>\d(?:\.\d{1,2})?|normal|regular|double|"
    r"twice|half|one and a half)(?P<x> ?x| times)?(?: (?:the )?(?:normal |playback )?(?P<s>speed))?"
    rf"{_POLITE}",
    re.I,
)
_SPEEDS = {"normal": 1.0, "regular": 1.0, "double": 2.0, "twice": 2.0, "half": 0.5}
_SPEEDS["one and a half"] = 1.5


def _seconds(text: str | None) -> float | None:
    if text is None or text in _A_BIT:
        return 0.0  # as far as the player's own key goes
    minutes = spoken_minutes(re.sub(r"\bsecs?\b", "seconds", text))
    return round(minutes * 60) if minutes else None


def player_call(phrase: str, raw: str) -> Call | None:
    """ "Go back 30 seconds", "full screen", "play it at 1.5 speed"."""
    for shapes, action in ((_AHEAD, "forward"), (_BACK, "back")):
        for shape in shapes:
            match = shape.match(phrase)
            seconds = _seconds(match["t"]) if match else None
            if seconds is not None:
                return "video_control", {
                    "action": action, **({"amount": seconds} if seconds else {})
                }  # fmt: skip
    for pattern, action in _CONTROLS:
        if pattern.fullmatch(phrase):
            return "video_control", {"action": action}
    speed = _SPEED.match(raw)
    if speed and (speed["x"] or speed["s"] or re.search(r"\bspeed\b", raw, re.I)):
        words = speed["n"].casefold()
        amount = _SPEEDS.get(words) or spoken_number(words)
        return "video_control", {"action": "speed", "amount": amount} if amount else {}
    return None


# Tabs by name

_WHERE = rf"(?: (?:in|on) (?:the |my )?(?P<b>{BROWSER})(?: browser)?)?"
_SITE_TAB = re.compile(
    rf"^(?:open|make|start|create|give me|get me|add)(?: up)?(?: me)? (?:a |an |another |one )"
    rf"(?:new )?(?P<t>.+?) tab{_WHERE}$"
)
_TAKE_ME = r"(?:go|switch|move|change|jump|take me)(?: back| over)? to"
_GO_TO_TAB = (
    re.compile(
        rf"^(?:{_TAKE_ME}|show(?: me)?|open|find|bring up|"
        rf"focus(?: on)?|select) (?:the |my |that )?(?P<t>.+?) tab{_WHERE}$"
    ),
    re.compile(
        rf"^(?:{_TAKE_ME}|show(?: me)?|find|bring up) "
        rf"(?:the |my |that )?tab (?:(?:number|with|called|named|about|for|of) )?(?:the )?"
        rf"(?P<t>.+?){_WHERE}$"
    ),
)
_CLOSE_TAB = re.compile(rf"^close (?:the |my |that )?(?P<t>.+?) tab{_WHERE}$")
_NOT_A_NAME = re.compile(
    r"^(?:(?:a |an )?(?:new|next|previous|blank|empty|fresh|another|other|same|current|open|this|"
    r"that|closed|private|incognito|pinned|all|every)\b.*|.*\b(?:closed|new|private|incognito)|"
    r".*\band (?:then )?(?:open|make|go|close|search|play|switch|show)\b.*)$"
)


def tab_call(phrase: str, *, browser: bool) -> Call | None:
    """ "Go to the YouTube tab", "close the Gmail tab", "open a YouTube tab". `browser`: that is
    the window you look at. Elsewhere only a site Jarvis knows counts: Word has a Home tab too."""

    def where(match: re.Match[str]) -> dict[str, str]:
        named = re.sub(r"^(?:the |my )", "", match["b"] or "")
        return {"browser": named} if named and "browser" not in named else {}

    site = _SITE_TAB.match(phrase)
    if site:
        address = site_address(site["t"])
        return ("open_url", {"url": address, **where(site)}) if address else None
    for shape, action in (*((s, "switch") for s in _GO_TO_TAB), (_CLOSE_TAB, "close")):
        match = shape.match(phrase)
        if match and not _NOT_A_NAME.match(match["t"]):
            name = match["t"].strip()
            if browser or match["b"] or site_address(name):
                return "browser_tab", {"action": action, "tab": name, **where(match)}
    return None


# Searching the site you look at

# Not "this page": "find price on this page" is about the words on it.
_THIS_SITE = r"(?:here|in here|(?:on |in )?(?:this|the) (?:site|website))"
_IN_THE_BOX = (
    re.compile(rf"^(?:search|look) {_THIS_SITE}(?: for)? (?P<q>.+?){_POLITE}", re.I),
    re.compile(rf"^(?:search for|look for|find|search) (?P<q>.+?) {_THIS_SITE}{_POLITE}", re.I),
    re.compile(
        r"^(?:type|write|enter|put) (?P<q>.+?) (?:in|into|on) the search (?:box|bar|field)"
        rf"(?:{_AND}(?:press|hit) enter|{_AND}search(?: for it)?)?{_POLITE}",
        re.I,
    ),
    re.compile(
        rf"^(?:click(?: on)?|use|go to) the search (?:box|bar|field){_AND}"
        rf"(?:search for|search|type|write|look for) (?P<q>.+?){_POLITE}",
        re.I,
    ),
)
# Not "search jira for bugs": that names a place, and "search for it" names nothing.
_SEARCH_FOR = re.compile(
    r"^(?:search for|look for|search(?! for\b)(?! .* for )) "
    rf"(?!(?:it|this|that|them|these|those|something|anything){_POLITE})(?P<q>.+?){_POLITE}",
    re.I,
)
_THE_WEB = re.compile(
    r"\b(?:google|bing|the (?:web|internet|net)|online|"
    r"my (?:files?|notes|mail|inbox|e-?mails?|documents?|folders?|messages|calendar|computer|"
    r"pc)|[\w-]+\.(?:com|in|org|net|io|dev|ai|co|pdf|docx?|xlsx?|txt)|"
    r"(?:file|folder|document|spreadsheet)s?)\b|"
    rf" in (?:a |the |my |your )?(?:(?:new|another|separate) (?:tab|window)|browser|{BROWSER})\b",
    re.I,
)


def search_here_call(raw: str, site: str | None) -> Call | None:
    """`site`: the one in the browser window you look at, None when it is not one Jarvis knows."""
    if _THE_WEB.search(raw) or search_call(raw) is not None:
        return None
    for shape in _IN_THE_BOX:
        match = shape.match(raw)
        if match:
            return "search_here", {"query": _words(match["q"])}
    match = _SEARCH_FOR.match(raw) if site in SEARCHED else None
    query = _words(match["q"]) if match else ""
    if not query or query.casefold().startswith("and ") or site_address(query.casefold()):
        return None
    return "search_here", {"query": query}


# With YouTube in front, "slow down" and "look for the keys" are commands. They are also what
# people say to each other, and what the film itself says.

_ABOUT_A_VIDEO = re.compile(
    r"\b(?:videos?|captions?|subtitles?|full ?screen|theat(?:er|re) mode|rewind|fast ?forward|skip|"
    r"seconds?|minutes?|(?:normal|double|half|\d(?:\.\d+)?) speed)\b"
)


def needs_the_page(tool: str, raw: str, phrase: str) -> bool:
    """Whether a sentence is a command only because of the site in front. Hands-free listening
    then asks as well whether it was meant for Jarvis (ADR-127)."""
    if tool == "play_youtube":
        return play_call(raw, youtube=False) is None
    if tool == "search_here":
        return search_here_call(raw, None) is None
    return tool == "video_control" and _ABOUT_A_VIDEO.search(phrase) is None
