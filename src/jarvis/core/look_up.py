"""Questions whose answer is on the web, so no model has to choose the search first (ADR-200).

- Said outright: "google how tall is mount everest", "search the web for ...", "look up ...".
- Facts that change, or that a small model makes up: who holds an office, who won, the score, how
  old somebody is, what something costs, when it comes out.

The search is your own words. What is about you, the PC, or somebody you know is never searched for,
unless you say "google" or "the web": "how old is my dog", "what did Ravi say", "who won it".
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from typing import Any

from jarvis.core.prompts import related_memories

Call = tuple[str, dict[str, Any]]


def _patterns(*written: str) -> list[re.Pattern[str]]:
    return [re.compile(pattern, re.I) for pattern in written]


_WEB = r"(?:the )?(?:web|internet|net|google|bing)"
_OUTRIGHT = _patterns(
    r"^(?:do |run )?(?:an? |the )?(?:quick )?(?:google|web|internet|online) search "
    r"(?:for|on|about) (?P<q>.+)$",
    rf"^(?:search|check|browse|look|ask)(?: on| in| through)? {_WEB} "
    r"(?:for|about|on|to (?:find|see|check)(?: out)?) (?P<q>.+)$",
    r"^(?:search|look|check)(?: for| up)? online (?:for |about )?(?P<q>.+)$",
    r"^(?:search(?: for)?|look(?: for| up)?|find(?: out)?|check) (?P<q>.+?) "
    rf"(?:(?:on|in|from) {_WEB}|online)$",
    # Not the apps and pages of that company: "google maps"
    r"^google (?:for )?(?!(?:chrome|maps?|drive|docs|sheets|slides|photos|translate|calendar|meet|"
    r"play|pay|keep|earth|lens|search|home|assistant|account|my activity)\b)(?P<q>.+)$",
)
# These leave open where to look.
_LOOK = re.compile(
    r"^(?:look up|search(?: up| for)?|find out|find (?:me )?(?:some )?info(?:rmation)? "
    r"(?:on|about|for)) (?P<q>.+)$",
    re.I,
)
# "Search myintranet for x": a place that no rule knows
_SOMEWHERE = re.compile(r"^search (?!for |up )\S+(?: \S+){0,2} (?:for|to find) ", re.I)
_AT_THE_END = re.compile(r"(?:,? (?:please|for me|thanks|thank you|now|quickly))+$", re.I)

# Words that point at you, at somebody you talk about, or at something in front of you
_BACK = re.compile(
    r"\b(?:this|that|these|those|it|it's|its|he|she|him|her|his|hers|they|them|their|here)\b", re.I
)
_POINTS = re.compile(
    _BACK.pattern + r"|\b(?:my|mine|our|ours|we|(?<!the )us|me|i|i'm|i've|you|your|yours|yourself|"
    r"theirs|there|someone|somebody|anyone|anybody)\b",
    re.I,
)
_HERE = re.compile(
    r"\b(?:reports?|e ?mails?|mails?|messages?|files?|documents?|codes?|commits?|notes?|meetings?|"
    r"presentations?|invites?|apps?|windows?|screens?|screenshots?|pc|computer|laptop|phone|"
    r"battery|calendars?|appointments?|reminders?|alarms?|timers?|tabs?|folders?|downloads?|"
    r"chats?|calls?|notifications?|claude|jarvis|volume|brightness|(?<!what )time|"
    r"(?<!release )date|day|weather|temperature|forecast|wi ?fi|bluetooth|network|sound|"
    r"microphone|camera|printer|memory|disk|storage|clipboard|build|tests?|server|container|"
    r"branch|repo|repository|pull request|task|tasks|to do)\b",
    re.I,
)

_OFFICE = (
    r"(?:(?:deputy |vice |prime |chief |home |finance |foreign |defen[cs]e |former |first |new |"
    r"current |next |present )*(?:president|minister|chancellor|king|queen|pope|governor|mayor|"
    r"ceo|cto|cfo|chairman|chairperson|co ?founders?|founders?|owners?|captain|coach|author|"
    r"inventor|chief justice|richest (?:person|man|woman)))"
)
_EVENT = (
    r"(?:match|matches|game|games|finals?|semi ?finals?|series|tournament|world cup|cup|ipl|"
    r"olympics|race|grand prix|elections?|eclipse|festival|launch|premiere)"
)
_FEAST = (
    r"(?:diwali|deepavali|holi|eid(?: al (?:fitr|adha))?|ramadan|ramzan|bakrid|muharram|navratri|"
    r"dussehra|dasara|ganesh chaturthi|raksha ?bandhan|janmashtami|onam|pongal|ugadi|"
    r"(?:makar )?sankranti|(?:maha )?shivratri|ram navami|guru nanak jayanti|easter|good friday|"
    r"thanksgiving|(?:chinese|lunar) new year|hanukkah|ash wednesday|mother's day|father's day|"
    r"black friday)"
)
_GOODS = (
    r"(?:petrol|diesel|gas|fuel|lpg|cng|milk|onions?|tomato(?:es)?|eggs?|gold|silver|electricity)"
)
_ASK = r"(?:(?:what's|what is|what was|what are|tell me|check|show me|get me|find|give me) )?"
_NEW = r"(?:the )?(?:(?:latest|live|current|newest|recent|breaking|final|full|new|today's) )*"

_FACTS = _patterns(
    # Who
    rf"who(?:'s| is| was| are| were) (?:an? |the )?(?:[\w'&. -]{{2,40}} )?{_OFFICE}"
    r"(?: (?:of|in|at|for|to) .+)?(?: now| right now| currently| today)?",
    rf"(?:what's|what is) the name of the {_OFFICE} (?:of|in) .+",
    r"who (?:owns|founded|invented|discovered|wrote|directed|sang|sings|composed|painted|hosts|"
    r"played|plays) .{3,}",
    r"who(?:'s| is| was| are) the (?:actor|actress|singer|writer|hero|heroine|villain|director|"
    r"composer|host|guy|man|woman|girl|boy) .{3,}",
    # Sport, elections, and other dates
    r"who (?:won|win|wins|will win|is winning|lost|beat|scored|is playing|topped) .{3,}",
    rf"{_ASK}{_NEW}(?:scores?|scorecard|points table|standings|results?)"
    r" (?:of|in|for|from|between) .+",
    r"(?:did|will|has|have) .{2,40} (?:win|won|beat|lose|lost|qualify|qualified)\b.*",
    rf"(?:when|what time|where)(?:'s| is| does| do| did| will| was| are)? .*\b{_EVENT}\b.*",
    rf"(?:when is|when's|what (?:day|date) is|how many days (?:till|until|to)) {_FEAST}.*",
    r"(?:is .+ a (?:public |bank |national )?holiday|is there a (?:public |bank )?holiday .+|"
    r"when is the next (?:public |bank |national )?holiday.*)",
    # Numbers that change, or that are easily made up
    r"(?:when|where|what year|which year|in which year) (?:was|were|is|did|does) .+ (?:founded|"
    r"invented|built|made|established|discovered|released|come out|coming out|release|launch|"
    r"launched|start|started|end|ended)\b.*",
    r"(?:what's|what is) the (?:population|area|gdp|literacy rate) of .+",
    r"(?:tell me )?(?:the )?(?:current |total )?population (?:of|in) .+",
    r"how many people (?:live|are|are there) in .+",
    r"how far is .+ from .+",
    r"(?:what's|what is) the distance (?:between .+ and .+|from .+ to .+)",
    # What things cost
    rf"{_ASK}(?:how much is )?{_NEW}{_GOODS} (?:price|prices|rate|rates|cost)\b.*",
    rf"{_ASK}{_NEW}(?:price|cost|rate) of (?:an? .+|.*\d.*|{_GOODS} .+|.+ in [a-z]+)",
    r"how much (?:does|do|did|will|would) .+ cost\b.*",
    r"how much (?:is|are) (?:an? |the )(?:new |latest )?[a-z][\w -]*\b(?:\w*\d\w*|pro|max|ultra)"
    r"\b.*",
    # What is new
    r"(?:(?:what's|what is) )?(?:the )?release date (?:of|for) .+",
    r"(?:is|are) .+ (?:out yet|released(?: yet)?|coming out.*)",
    rf"(?:(?:is there )?any |{_ASK}){_NEW}(?:news|updates?|headlines) (?:about|on|from|of|in) .+",
    r"what(?:'s| is) (?:happening|going on) (?:in|at) .+",
    r"what happened (?:in|at|to|with|on) .+",
    r"(?:(?:what's|what is|which is|what are) )?the (?:latest|newest|most recent) .{3,}",
    r"latest (?!\w+$).{5,}",
    rf"{_ASK}(?:the )?(?:reviews?|ratings?) (?:of|for) .+",
    r"(?:what are |which are |tell me |show me )?(?:the )?(?:best|top|cheapest)(?: \w+)? .+ "
    r"(?:under|below|less than|within) (?:rs\.? |rupees |\$|\u20b9)?\d.*",
)
# About somebody by name. What you told Jarvis about them comes before what strangers write.
_SOMEBODY = _patterns(
    r"who(?:'s| is| was) (?!(?:the|an?|in|on|at|calling|coming|going|speaking|talking|online|free|"
    r"available|next|up|first|home|that)\b)[a-z][\w'.-]+(?: [a-z][\w'.-]*){1,3}",
    r"how (?:old|tall|rich) (?:is|was|are) .{3,}",
    r"(?:what's|what is|what was) .{3,40}'s (?:age|height|net worth|birthday|real name|full name|"
    r"wife|husband|salary|population)",
    r"(?:what's|what is) the (?:age|height|net worth) of .+",
    r"(?:when|where|what year|which year|in which year) (?:was|were|did) .+ (?:born|die|died)\b.*",
)


def _mine(text: str, names: Iterable[str]) -> bool:
    """Whether it is about you, something here, or somebody you know."""
    lowered = text.casefold()
    return (
        _POINTS.search(lowered) is not None
        or _HERE.search(lowered) is not None
        or any(re.search(rf"\b{re.escape(name)}\b", lowered) for name in names if len(name) > 1)
    )


def _asked(phrase: str, patterns: Iterable[re.Pattern[str]]) -> bool:
    return any(pattern.fullmatch(phrase) for pattern in patterns)


def web_call(
    phrase: str, raw: str, names: Iterable[str] = (), facts: Sequence[str] = ()
) -> Call | None:
    """`phrase` has nothing around it, and `raw` is as you said it. `names` are the people you
    know, in small letters, and `facts` what Jarvis remembers for you."""
    said = raw.strip(" ?!.,")
    for pattern in _OUTRIGHT:
        match = pattern.match(said)
        if match:
            words = _AT_THE_END.sub("", match["q"]).strip(" ?!.,")
            # "Search the web for what they mention": that needs somebody who knows what came before
            refers = _BACK.search(words) or _POINTS.fullmatch(words)
            return None if refers else ("web_search", {"query": words})
    look = _LOOK.match(said)
    if look:
        words = _AT_THE_END.sub("", look["q"]).strip(" ?!.,")
        a_file = re.match(r"(?:the|an?) (?!\w+ (?:of|in|for)\b)|.*\.\w{2,4}$", words, re.I)
        if a_file or _SOMEWHERE.match(said) or _mine(words, names) or len(words) < 3:
            return None
        return "web_search", {"query": words}
    known = related_memories(phrase, list(facts))
    if _asked(phrase, _FACTS) or (not known and _asked(phrase, _SOMEBODY)):
        return None if _mine(phrase, names) else ("web_search", {"query": said})
    return None
