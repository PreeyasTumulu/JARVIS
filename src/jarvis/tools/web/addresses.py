"""The sites Jarvis knows by name, and their addresses.

A module of its own, with nothing of Jarvis in it: opening an app looks here too, because a
browser can put a site in the Start menu as if it were an app (ADR-142).
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

# {q} is the query, form encoded (spaces as +); {p} is the query path encoded (spaces as %20).
SITES: dict[str, str] = {
    "youtube": "https://www.youtube.com/results?search_query={q}",
    "youtube music": "https://music.youtube.com/search?q={q}",
    "google": "https://www.google.com/search?q={q}",
    "google maps": "https://www.google.com/maps/search/{p}",
    "google images": "https://www.google.com/search?tbm=isch&q={q}",
    "google news": "https://news.google.com/search?q={q}",
    "wikipedia": "https://en.wikipedia.org/w/index.php?search={q}",
    "amazon": "https://www.amazon.in/s?k={q}",
    "flipkart": "https://www.flipkart.com/search?q={q}",
    "github": "https://github.com/search?q={q}",
    "reddit": "https://www.reddit.com/search/?q={q}",
    "stack overflow": "https://stackoverflow.com/search?q={q}",
    "spotify": "https://open.spotify.com/search/{p}",
    "x": "https://x.com/search?q={q}",
    "linkedin": "https://www.linkedin.com/search/results/all/?keywords={q}",
    "imdb": "https://www.imdb.com/find/?q={q}",
    "netflix": "https://www.netflix.com/search?q={q}",
    "duckduckgo": "https://duckduckgo.com/?q={q}",
    "pypi": "https://pypi.org/search/?q={q}",
    "npm": "https://www.npmjs.com/search?q={q}",
    "hugging face": "https://huggingface.co/search/full-text?q={q}",
    "swiggy": "https://www.swiggy.com/search?query={q}",
    "zomato": "https://www.zomato.com/search?q={q}",
}
ALIASES = {
    "yt": "youtube",
    "maps": "google maps",
    "wiki": "wikipedia",
    "twitter": "x",
    "stackoverflow": "stack overflow",
    "huggingface": "hugging face",
    "images": "google images",
    "news": "google news",
}
# Sites with a front page to open and no search address.
PAGES = {
    "gmail": "https://mail.google.com",
    "google calendar": "https://calendar.google.com",
    "google drive": "https://drive.google.com",
    "google docs": "https://docs.google.com",
    "google sheets": "https://sheets.google.com",
    "google slides": "https://slides.google.com",
    "google maps": "https://www.google.com/maps",
    "chatgpt": "https://chatgpt.com",
    "whatsapp web": "https://web.whatsapp.com",
    "instagram": "https://www.instagram.com",
    "facebook": "https://www.facebook.com",
    "hotstar": "https://www.hotstar.com",
}
# What Chrome calls its own sites in the Start menu. Said without an app of that name, "docs" and
# "drive" can mean your files, so these count only for such an app.
_GOOGLE = ("calendar", "drive", "docs", "sheets", "slides")
_AS_INSTALLED = {name: f"google {name}" for name in _GOOGLE}
# "for X" while you look at one of these means there: they are searched, not read.
SEARCHED = {"youtube", "youtube music", "google maps", "wikipedia", "amazon", "flipkart"}
SEARCHED |= {"spotify", "imdb", "netflix", "swiggy", "zomato"}
_COUNT = re.compile(r"^\(\d+\+?\)\s*")  # "(3) YouTube": three notifications
_MORE_PAGES = re.compile(r"\s+and \d+ more pages?$", re.I)  # Edge
_PART = re.compile("\\s+[-|:\u00b7\u2013\u2014]\\s+|:\\s+")
_ENDING = re.compile(r"\.(?:com|in|org|co\.uk)$", re.I)


def site_address(name: str) -> str | None:
    """The front page of a site Jarvis knows by exactly this name."""
    known = ALIASES.get(name, name)
    if known in PAGES:
        return PAGES[known]
    if known not in SITES:
        return None
    parts = urlsplit(SITES[known])
    return f"{parts.scheme}://{parts.netloc}"


def installed_site(app: str) -> str | None:
    """The address of a site that a browser installed as an app under this name."""
    name = " ".join(app.casefold().split())
    return site_address(_AS_INSTALLED.get(name, name))


def site_shown(title: str) -> str | None:
    """The site in a browser window's title: "lofi beats - YouTube - Brave" is "youtube". Pages
    put their site last, so the part nearest the end counts. Only full names: "News" and "Maps"
    are what people call a site, and what any page can be called."""
    for part in reversed(_PART.split(title)):
        name = _ENDING.sub("", _MORE_PAGES.sub("", _COUNT.sub("", part.strip()))).casefold()
        if name != "x" and (name in SITES or name in PAGES):
            return name
    return None
