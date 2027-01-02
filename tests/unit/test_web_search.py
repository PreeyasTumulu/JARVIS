"""Web search over several services: who is asked, in what order, and what comes back."""

from __future__ import annotations

from typing import Any, ClassVar

import httpx
import pytest

from jarvis.adapters.http import ApiClient
from jarvis.config import SearchSettings
from jarvis.storage.db import Database
from jarvis.tools.base import ToolError
from jarvis.tools.web.search import WebSearch, plain
from tests.conftest import FakeSearch, FakeWeb, MakeApp, reply

KEENABLE = "api.keenable.ai/v1/search"
WIKIPEDIA = "en.wikipedia.org/w/api.php"
NADELLA = {
    "results": [
        {
            "title": "**Satya Nadella** - Source",
            "url": "https://news.example.com/satya",
            "snippet": "# Satya\n[Nadella](https://x.example/n) is ![photo](https://x.example/p.jpg)"
            " the | CEO |\n| --- | --- |\nof `Microsoft`.",
            "published_at": "2026-12-31T07:36:39Z",
        },
        {"title": "Microsoft", "url": "https://example.com/ms", "snippet": None},
    ]
}
EVEREST = {
    "query": {
        "pages": [
            {"title": "Himalayas", "index": 2, "fullurl": "https://w.example/h", "extract": "A"},
            {"title": "Mount Everest", "index": 1, "fullurl": "https://w.example/e"},
        ]
    }
}


class FakeDdgs:
    """Stands in for ddgs.DDGS: what it finds, and what it was asked."""

    found: ClassVar[list[dict[str, str]] | Exception] = []
    asked: ClassVar[list[tuple[str, str]]] = []

    def text(self, query: str, *, region: str, max_results: int) -> list[dict[str, str]]:
        FakeDdgs.asked.append((query, region))
        if isinstance(FakeDdgs.found, Exception):
            raise FakeDdgs.found
        return FakeDdgs.found[:max_results]


@pytest.fixture(autouse=True)
def ddgs(monkeypatch: pytest.MonkeyPatch) -> type[FakeDdgs]:
    from ddgs.exceptions import DDGSException

    FakeDdgs.found = DDGSException("No results found.")
    FakeDdgs.asked = []
    monkeypatch.setattr("ddgs.DDGS", FakeDdgs)
    return FakeDdgs


def search(web: FakeWeb, env: dict[str, str] | None = None, **settings: Any) -> WebSearch:
    http = httpx.AsyncClient(transport=httpx.MockTransport(web.handle))
    api = ApiClient(Database(":memory:"), http=http, env=env or {})
    return WebSearch(api, SearchSettings(**settings))


async def test_the_first_service_answers_and_no_other_is_asked(
    web: FakeWeb, ddgs: type[FakeDdgs]
) -> None:
    web.route(KEENABLE, NADELLA)
    first, second = await search(web).search("who is the ceo of microsoft", 5)
    assert (first.title, first.date) == ("Satya Nadella - Source", "2026-12-31")
    assert first.snippet == "Satya Nadella is the CEO of Microsoft."
    assert (second.snippet, second.date) == ("", "")
    (request,) = web.requests
    assert request.url.path.endswith("/public")
    assert request.headers["X-Keenable-Title"] == "Jarvis"  # it refuses a request without a name
    assert dict(request.url.params)["query"] == "who is the ceo of microsoft"
    assert dict(request.url.params)["moderation"] == "moderate"
    assert ddgs.asked == []


async def test_your_own_key_goes_in_the_header_only(web: FakeWeb) -> None:
    web.route(KEENABLE, NADELLA)
    await search(web, {"KEENABLE_API_KEY": "keen_secret"}).search("x", 5)
    (request,) = web.requests
    assert request.url.path == "/v1/search"
    assert request.headers["X-API-Key"] == "keen_secret"
    assert "keen_secret" not in str(request.url)


@pytest.mark.parametrize("status", [429, 500, 503, 404])
async def test_when_one_refuses_the_next_is_asked_at_once(
    web: FakeWeb, ddgs: type[FakeDdgs], status: int
) -> None:
    web.route(KEENABLE, {"error": "no"}, status=status)
    ddgs.found = [{"title": "Everest", "href": "https://e.example", "body": "8,849 m"}]
    (hit,) = await search(web, region="in-en").search("how tall is mount everest", 5)
    assert (hit.title, hit.url, hit.snippet) == ("Everest", "https://e.example", "8,849 m")
    assert ddgs.asked == [("how tall is mount everest", "in-en")]
    assert web.hits(KEENABLE) == 1  # not tried twice: somebody else can answer


async def test_when_one_finds_nothing_the_next_is_asked(web: FakeWeb, ddgs: type[FakeDdgs]) -> None:
    web.route(KEENABLE, {"results": []})
    ddgs.found = [{"title": "A", "href": "https://a.example", "body": "b"}]
    assert [hit.title for hit in await search(web).search("x", 5)] == ["A"]


async def test_wikipedia_is_the_last_and_in_its_own_order(web: FakeWeb) -> None:
    web.route(KEENABLE, {"results": []})
    web.route(WIKIPEDIA, EVEREST)
    hits = await search(web).search("how tall is mount everest", 5)
    assert [hit.title for hit in hits] == ["Mount Everest", "Himalayas"]


async def test_nothing_anywhere_is_no_error(web: FakeWeb) -> None:
    web.route(KEENABLE, {"results": []})
    web.route(WIKIPEDIA, {"batchcomplete": True})  # this is how it says "nothing"
    assert await search(web).search("qwzx", 5) == []


async def test_without_internet_it_says_so(web: FakeWeb) -> None:
    with pytest.raises(ToolError, match="can't reach the internet"):
        await search(web).search("x", 5)


async def test_when_all_refuse_it_says_so(web: FakeWeb) -> None:
    web.route(KEENABLE, {}, status=429)
    web.route(WIKIPEDIA, {}, status=429)
    web.route("www.msftconnecttest.com", content="ok")
    with pytest.raises(ToolError, match="not answering right now"):
        await search(web).search("x", 5)


async def test_the_order_is_yours(web: FakeWeb, ddgs: type[FakeDdgs]) -> None:
    web.route(WIKIPEDIA, EVEREST)
    await search(web, engines=["wikipedia"]).search("x", 5)
    assert (web.hits(WIKIPEDIA), web.hits(KEENABLE), ddgs.asked) == (1, 0, [])


@pytest.mark.parametrize(
    ("markdown", "words"),
    [
        ("[Delhi](https://b.example/Delhi), [India](https://b.example/India)", "Delhi, India"),
        ("a ![x](https://i.example/a.svg)**b**", "a b"),
        ("cut in a [link](https://b.exam", "cut in a link"),
        ("| 1 | **Lenovo** | 54,990 |\n|---|:--|", "1 Lenovo 54,990"),
        ("# Title\nC# and 5 * 3 [1] and f(x)", "Title C# and 5 * 3 [1] and f(x)"),
        ("", ""),
    ],
)
def test_markdown_becomes_words(markdown: str, words: str) -> None:
    assert plain(markdown) == words


async def test_the_model_gets_a_date_only_where_there_is_one(make_app: MakeApp) -> None:
    from jarvis.tools.web.search import SearchHit

    hits = [SearchHit("A", "https://a.example", "b", "2026-12-31"), SearchHit("C", "", "d")]
    h = make_app([reply("", ("web_search", {"query": "x"})), reply("b.")], search=FakeSearch(hits))
    await h.app.agent.run_turn("what is new with x")
    shown = str(h.llm.requests[-1])
    assert shown.count("2026-12-31") == 1
    assert "'date': ''" not in shown
    assert '"date": ""' not in shown
