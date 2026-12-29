"""Search a named website (YouTube, Wikipedia, Amazon, ...) and show its results page.

The local model does not reliably chain "open the site, find the search box, type, submit"
(RISKS.md R25), and "search youtube for lofi" became a general web search read aloud. Every
big site has a search address, so Jarvis builds it and opens it in your default browser (where
you are signed in). Sites can be added or changed under [search] sites in config.

"Search for lofi", said while you look at a site, uses the search box of that page (ADR-146).
"""

from __future__ import annotations

import asyncio
import contextlib
from typing import Any
from urllib.parse import quote, quote_plus

from rapidfuzz import fuzz, process

from jarvis.platform import sendinput, uia, web_page
from jarvis.platform import windows as win
from jarvis.platform.com import run_com
from jarvis.tools.apps import front
from jarvis.tools.base import Prepared, Risk, Sensitivity, ToolContext, ToolError, ToolResult
from jarvis.tools.media.spotify import open_uri
from jarvis.tools.registry import tool
from jarvis.tools.ui.tools import FIELD_KINDS, bring_forward, still_in_front
from jarvis.tools.web import youtube
from jarvis.tools.web.addresses import ALIASES, SITES, site_shown
from jarvis.tools.web.tabs import browser_exe, chosen_browser, open_page

MATCH_THRESHOLD = 80
BOX_WAIT_S = 2.0
ANSWER_WAIT_S = 4.0
POLL_S = 0.2
CTRL, A = 0x11, 0x41
MAX_QUERY = 200


def known_sites(ctx: ToolContext) -> dict[str, str]:
    return {**SITES, **{k.casefold(): v for k, v in ctx.settings.search.sites.items()}}


def resolve_site(name: str, sites: dict[str, str]) -> str | None:
    wanted = " ".join(name.casefold().replace(".com", "").replace("www.", "").split())
    wanted = ALIASES.get(wanted, wanted)
    if wanted in sites:
        return wanted
    match = process.extractOne(wanted, list(sites), scorer=fuzz.WRatio)
    return str(match[0]) if match and match[1] >= MATCH_THRESHOLD else None


def search_address(template: str, query: str) -> str:
    return template.replace("{q}", quote_plus(query)).replace("{p}", quote(query, safe=""))


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PUBLIC, timeout_s=15, egress=True)
async def search_site(ctx: ToolContext, site: str, query: str, browser: str = "") -> ToolResult:
    """Search one website and show its results in a new tab of the user's browser: "search youtube
    for lofi music", "look up Alan Turing on wikipedia", "open a new tab and search for flights"
    (site "google"). Use this instead of web_search whenever the user names a site, a tab, or
    their browser.

    Args:
        site: The website, for example "youtube", "wikipedia", "amazon", "github", "maps".
        query: What to search for on that site, for example "lofi music".
        browser: The browser if the user named one, for example "brave". Leave out otherwise.
    """
    if site == "spotify" and not browser and await ctx.services.apps.get("Spotify"):
        before = await front.windows_now()
        await asyncio.to_thread(open_uri, f"spotify:search:{quote(query, safe='')}")
        shown = await front.show(before, lambda window: window.exe.casefold() == "spotify")
        return ToolResult.success(
            data={"site": site, "query": query},
            speech=f"Here is {query} in Spotify.{front.said(shown)}",
        )
    shown = await open_page(ctx_url(ctx, site, query), await browser_exe(ctx, browser))
    return ToolResult.success(
        data={"site": site, "query": query},
        speech=f"Here are the {site} results for {query}.{front.said(shown)}",
    )


def ctx_url(ctx: ToolContext, site: str, query: str) -> str:
    sites = known_sites(ctx)
    return search_address(sites[site], query)


@search_site.preparer
async def _prepare_search_site(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    query = " ".join(str(args["query"]).split())
    if not query:
        raise ToolError("There is nothing to search for. Ask the user what to look up.")
    sites = known_sites(ctx)
    site = resolve_site(str(args["site"]), sites)
    if site is None:
        names = ", ".join(sorted(sites)[:12])
        raise ToolError(
            f"I don't know how to search '{args['site']}'. I know {names}, and more. "
            "For another site, use browser_open with its address and search."
        )
    url = search_address(sites[site], query)
    name, _exe, risk, reason = await chosen_browser(ctx, str(args.get("browser") or ""))
    return Prepared(
        args={"site": site, "query": query, **({"browser": name} if name else {})},
        summary=f"Open {url}" + (f" in {name}" if name else ""),
        risk=risk,
        reason=reason,
    )


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PUBLIC, timeout_s=30, egress=True)
async def search_here(ctx: ToolContext, query: str) -> ToolResult:
    """Search the website the user is looking at, with the search box of that page: "search for
    lofi" on YouTube, "search this site for red shoes", "type jazz in the search box". For a site
    that is not open use search_site, and for an answer from the web use web_search.

    Args:
        query: What to search for on that site, for example "lofi music".
    """
    window = await _page_in_front()
    site = site_shown(window.title)
    where = site.title().replace("Youtube", "YouTube") if site else "this site"
    await bring_forward(window, "the browser")
    if not await _in_search_box(window):
        if site is None or site not in known_sites(ctx):
            raise ToolError("I can't find a search box on this page.")
        shown = await open_page(ctx_url(ctx, site, query), window.exe.casefold())
        return ToolResult.success(
            data={"site": site, "query": query},
            speech=f"Here are the {where} results for {query}.{front.said(shown)}",
        )
    before = await _address(window)
    videos = await youtube.on_page(window) if site == "youtube" else []
    await still_in_front(window, "the browser", "")
    await asyncio.to_thread(sendinput.press_combo, [CTRL], A)  # over what is in the box
    await asyncio.to_thread(sendinput.type_unicode, query)
    await still_in_front(window, "the browser", ", with your words typed")
    await asyncio.to_thread(sendinput.press_combo, [], sendinput.VK_RETURN)
    for _ in range(max(1, int(ANSWER_WAIT_S / POLL_S))):
        await asyncio.sleep(POLL_S)
        now = await _address(window)
        if now and now != before:
            if site == "youtube":
                await youtube.new_list(window, videos)
            return ToolResult.success(
                data={"site": site, "query": query, "checked": True},
                speech=f"Here is {query} on {where}.",
            )
    return ToolResult.success(
        data={"site": site, "query": query, "checked": False},
        speech=f"I searched {where} for {query}, but the page has not changed.",
    )


async def _page_in_front() -> win.WindowInfo:
    window = await asyncio.to_thread(front.in_front)
    if window is None or not front.has_tabs(window):
        raise ToolError("You are not looking at a website. Name one, for example YouTube.")
    return window


async def _address(window: win.WindowInfo) -> str:
    with contextlib.suppress(uia.UIAError):
        return await run_com(web_page.address, window.hwnd)
    return ""


async def _in_search_box(window: win.WindowInfo) -> bool:
    """Put the cursor in the page's search box, and look that it is in a field that takes text."""
    for _ in range(max(1, int(BOX_WAIT_S / POLL_S))):
        with contextlib.suppress(uia.UIAError):
            if not await run_com(web_page.focus_search, window.hwnd):
                return False
            await asyncio.sleep(POLL_S)
            field = await run_com(uia.focused_control, window.hwnd)
            return field is not None and field.kind in FIELD_KINDS and not field.password
        await asyncio.sleep(POLL_S)
    return False


@search_here.preparer
async def _prepare_search_here(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    query = " ".join(str(args["query"]).split())
    if not query or len(query) > MAX_QUERY:
        raise ToolError("Ask the user what to search for, in a few words.")
    site = site_shown((await _page_in_front()).title)
    return Prepared(args={"query": query}, summary=f"Search {site or 'this site'} for {query}")
