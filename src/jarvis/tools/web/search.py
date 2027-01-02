"""Web search: one tool over several services, asked in turn until one has results (ADR-199).

- `keenable`: a search service made for assistants. It takes requests without an account and
  answers in about half a second. With KEENABLE_API_KEY in .env it uses your own account.
- `ddgs`: a library that reads the result pages of ordinary search engines. They refuse
  programs now and then, so it is only the second choice.
- `wikipedia`: knows who, what, and where, but no news and no prices.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from typing import Any, Protocol

from jarvis.adapters.http import ApiClient, ProviderError
from jarvis.config import SearchSettings
from jarvis.tools.base import Risk, Sensitivity, ToolContext, ToolError, ToolResult
from jarvis.tools.registry import tool

log = logging.getLogger(__name__)

KEENABLE_URL = "https://api.keenable.ai/v1/search"
WIKIPEDIA_URL = "https://en.wikipedia.org/w/api.php"
SNIPPET_CHARS = 300
ANSWER_WITHIN_S = 4.0  # then the next service is asked

_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)?")
_TABLE = re.compile(r"\|[\s|:-]*")
_MARKS = re.compile(r"\*\*|`|^\s*#+\s", re.M)


@dataclass(frozen=True)
class SearchHit:
    title: str
    url: str
    snippet: str
    date: str = ""  # when the page was published, "2026-12-31", where the service knows it


class SearchBackend(Protocol):
    async def search(self, query: str, max_results: int) -> list[SearchHit]: ...


def plain(text: str) -> str:
    """Markdown as words: no pictures, no link addresses, no marks."""
    text = _LINK.sub(r"\1", _IMAGE.sub(" ", text))
    return " ".join(_TABLE.sub(" ", _MARKS.sub("", text)).split())


class WebSearch:
    """Asks the services of `[search] engines` in turn. The first one with results wins."""

    def __init__(self, api: ApiClient, settings: SearchSettings) -> None:
        self._api = api
        self._settings = settings
        self._engines: dict[str, Callable[[str, int], Awaitable[list[SearchHit]]]] = {
            "keenable": self._keenable,
            "ddgs": self._ddgs,
            "wikipedia": self._wikipedia,
        }

    async def search(self, query: str, max_results: int) -> list[SearchHit]:
        errors: list[ProviderError] = []
        for name in self._settings.engines:
            try:
                hits = await self._engines[name](query, max_results)
            except ProviderError as exc:
                log.info("search: %s", exc)
                errors.append(exc)
                continue
            if hits:
                return hits
        if len(errors) == len(self._settings.engines):
            # ddgs cannot tell "nothing found" from "no internet"; the others can
            clear = [error for error in errors if not error.miss] or errors
            raise ToolError(await self._api.explain(clear, "an answer from the web"))
        return []

    async def _keenable(self, query: str, max_results: int) -> list[SearchHit]:
        key = self._api.key("KEENABLE_API_KEY")
        data = await self._api.get_json(
            "keenable",
            KEENABLE_URL if key else f"{KEENABLE_URL}/public",
            params={
                "query": query,
                "max_results": max_results,
                "snippet_max_length": SNIPPET_CHARS,
                "mode": "realtime",
                "moderation": "moderate",
            },
            headers={"X-API-Key": key} if key else {"X-Keenable-Title": "Jarvis"},
            within_s=ANSWER_WITHIN_S,
        )
        return [
            SearchHit(
                plain(str(hit.get("title") or "")),
                str(hit.get("url") or ""),
                plain(str(hit.get("snippet") or "")),
                str(hit.get("published_at") or "")[:10],
            )
            for hit in data.get("results", [])
        ]

    async def _ddgs(self, query: str, max_results: int) -> list[SearchHit]:
        def ask() -> list[dict[str, Any]]:
            from ddgs import DDGS
            from ddgs.exceptions import DDGSException

            try:
                return list(
                    DDGS().text(query, region=self._settings.region, max_results=max_results)
                )
            except DDGSException as exc:
                # "No results found" and "every engine refused" are the same error here
                raise ProviderError("ddgs", str(exc), miss=True) from exc

        raw = await self._api.call("ddgs", lambda: asyncio.to_thread(ask))
        return [
            SearchHit(str(hit.get("title", "")), str(hit.get("href", "")), str(hit.get("body", "")))
            for hit in raw
        ]

    async def _wikipedia(self, query: str, max_results: int) -> list[SearchHit]:
        data = await self._api.get_json(
            "wikipedia",
            WIKIPEDIA_URL,
            params={
                "action": "query",
                "format": "json",
                "formatversion": 2,
                "generator": "search",
                "gsrsearch": query,
                "gsrlimit": min(max_results, 3),
                "prop": "extracts|info",
                "inprop": "url",
                "exintro": 1,
                "explaintext": 1,
                "exsentences": 3,
                "exlimit": "max",
            },
            within_s=ANSWER_WITHIN_S,
        )
        pages = sorted(data.get("query", {}).get("pages", []), key=lambda page: page["index"])
        return [
            SearchHit(page["title"], page.get("fullurl", ""), page.get("extract", ""))
            for page in pages
        ]


# Without this the smallest model counted: "There are four results. The names are Wikipedia, ...".
ANSWER_IT = (
    "Now answer the question itself, from what these say. Say the facts. Do not say how many "
    "results there are or what the websites are called."
)


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PUBLIC, untrusted=True, timeout_s=20, egress=True)
async def web_search(ctx: ToolContext, query: str) -> ToolResult:
    """Search the web and get the top results with titles, links and snippets.

    Use this for current events, facts you are unsure about, or anything that needs the internet.

    Args:
        query: What to search for, written as a search engine query.
    """
    hits = await ctx.services.search.search(query, ctx.settings.search.max_results)
    if not hits:
        return ToolResult.failure("The search returned no results.")
    known = [{k: v for k, v in asdict(hit).items() if v or k != "date"} for hit in hits]
    return ToolResult.success(data=known, hint=ANSWER_IT)
