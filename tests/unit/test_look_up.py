"""Questions that go to the web by a rule (ADR-200), and words and made-up texts that need no tool:
what each list must take, and what it must leave alone."""

from __future__ import annotations

import pytest

from jarvis.core.hands_on import front_call
from jarvis.core.look_up import web_call
from jarvis.core.tool_routing import WORDS_ONLY, select_tools
from jarvis.tools.web.search import SearchHit
from tests.conftest import FakeDesktop, FakeSearch, MakeApp, reply
from tests.meant import Said
from tests.unit.test_meant import routed

KNOWN = ["ravi", "mom", "priya sharma", "karthik"]


def found(said: str) -> str | None:
    call = web_call(said.casefold().strip(" ?."), said, KNOWN)
    return None if call is None else str(call[1]["query"])


OUTRIGHT = {
    "google how tall is mount everest": "how tall is mount everest",
    "google cheap flights to goa please": "cheap flights to goa",
    "Google my name": "my name",
    "search the web for best laptops under 60000": "best laptops under 60000",
    "search google for python tutorials": "python tutorials",
    "search python decorators on google": "python decorators",
    "check the internet for cyclone updates": "cyclone updates",
    "do a google search for good biryani": "good biryani",
    "search online for shoes": "shoes",
    "look up the capital of Peru": "the capital of Peru",
    "look up black holes": "black holes",
    "search for flights to delhi": "flights to delhi",
    "find out who won the match": "who won the match",
}

FACTS = """
who is the prime minister of india | who's the ceo of microsoft | who is india's prime minister
who is the captain of the indian cricket team | who is the president of the us | who is elon musk
who was alan turing | who is the actor in jawan | who wrote the alchemist | who owns twitter
who founded tesla | who won the match yesterday | who won the 2026 football world cup
what's the score of the cricket match | score of india vs australia | did india win yesterday
when is the next india match | what time does the india match start today
when is the election in bihar | when is diwali | how many days till diwali | when is holi 2027
is tomorrow a public holiday
how old is shah rukh khan | how tall is mount everest | when was einstein born
where was gandhi born | when did the second world war end
population of hyderabad | how many people live in tokyo | how far is hyderabad from goa
petrol price in hyderabad today | gold rate in hyderabad | price of an iphone 18
how much does a ps5 cost | how much is the iphone 18 pro | release date of gta 6 | is gta 6 out yet
any news about openai | what's happening in ukraine | what happened in parliament today
what's the latest iphone | reviews of the new kia seltos | best phones under 20000 rupees
"""

NOT_THE_WEB = """
how old is my dog | who is my manager | who is calling | who is it | who won | who won it
who's there | did ravi win | how old is mom | what did ravi say | who is ravi | who is priya
who is priya sharma
when is mom's birthday | how tall am i | who are you | who made you | who called | who messaged me
look up ravi's number | look up my bookings | search for the report | search for budget.xlsx
search my emails for the invoice | search for files about taxes | search | look up | find out
when does the meeting start | when is my next meeting | is the meeting over | who wrote the report
what's the latest email | what's the latest file | the latest download | what happened to my file
what's going on with the wifi | what's going on | what happened | what's the result of the build
how much does this cost | how much is it | how much is 100 dollars in rupees | price of reliance
google | open google | google chrome | google maps | google it | google this | google translate
search the web for it | search the web for what they mention | look that up online
what's the time in london | what's the weather in delhi | when does the timer end
when did i last ask about the weather | who sent the last message | what are the latest messages
"""


def each(text: str) -> list[str]:
    return [part.strip() for line in text.strip().splitlines() for part in line.split(" | ")]


@pytest.mark.parametrize(("said", "query"), OUTRIGHT.items())
def test_you_said_to_look_it_up(said: str, query: str) -> None:
    assert found(said) == query


@pytest.mark.parametrize("said", each(FACTS))
def test_facts_that_change_come_from_the_web(said: str) -> None:
    assert found(said) == said


@pytest.mark.parametrize("said", each(NOT_THE_WEB))
def test_what_is_about_you_is_never_searched_for(said: str) -> None:
    assert found(said) is None


def test_what_you_told_it_comes_before_what_strangers_write() -> None:
    """Hermes once searched the web for the user's own manager (ADR-065)."""
    facts = ["The user's manager is Karthik Reddy", "The user lives in India"]
    asked = "who is karthik reddy"
    assert web_call(asked, asked) == ("web_search", {"query": asked})
    assert web_call(asked, asked, facts=facts) is None
    office = "who is the prime minister of india"  # only the country is the same
    assert web_call(office, office, facts=facts) == ("web_search", {"query": office})
    outright = "google karthik reddy"
    assert web_call(outright, outright, facts=facts) == ("web_search", {"query": "karthik reddy"})


def test_a_place_no_rule_knows_is_left_to_the_model() -> None:
    assert found("search myintranet for x") is None
    assert found("search my company wiki for holidays") is None


def test_the_search_keeps_your_capitals() -> None:
    assert found("Who is the CEO of Microsoft?") == "Who is the CEO of Microsoft"


WORDS = """
define photosynthesis | define the word ubiquitous | what does ubiquitous mean
meaning of serendipity
what does the word serendipity mean | what does nasa stand for | what's the full form of ngo
what's the capital of australia | opposite of generous | give me a synonym for happy
what's another word for big | how do you say hello in french | how do i say thank you in telugu
what's good morning in hindi | what is water called in tamil | translate good morning to hindi
translate where is the station into spanish | write a poem about rain | write a haiku
write me a short poem about my cat | tell me a story | tell me a bedtime story about a dragon
tell me a joke | tell me another joke | give me a quote about success | sing a song
write a birthday wish for ravi | tell me a fun fact about space | can you define entropy
"""

NEEDS_A_TOOL = """
what does this error mean | what does this mean | what does that mean | what does it mean
translate this to hindi | translate this page to english | translate report.docx to hindi
translate the document to french | write a poem about rain and save it | write a poem in notepad
write a story and send it to ravi | write an email asking for leave | write a reply
define a new style | play a song | tell me the news | tell me about my day | tell ravi a joke
what's the capital gains tax on my shares | what's the password for the wifi
write a note about rain
make a song playlist | say that again | what do you mean | give me a list of files
"""


@pytest.mark.parametrize("said", each(WORDS))
def test_words_and_made_up_texts_need_no_tool(said: str, make_app: MakeApp) -> None:
    assert WORDS_ONLY.match(said)
    assert select_tools(said, make_app([]).app.registry) == []


@pytest.mark.parametrize("said", each(NEEDS_A_TOOL))
def test_what_has_to_go_somewhere_still_gets_its_tools(said: str) -> None:
    assert WORDS_ONLY.match(said) is None


async def test_the_model_only_words_the_answer(make_app: MakeApp) -> None:
    hits = [SearchHit("India v Australia", "https://example.com", "India won by 6 wickets.")]
    h = make_app([reply("India won by 6 wickets.")], search=FakeSearch(hits))
    turn = await h.app.agent.run_turn("who won the match yesterday")
    assert turn.text == "India won by 6 wickets."
    assert len(h.llm.requests) == 1  # it did not have to choose the search first
    assert not h.llm.tools_seen[0]  # and what a page says cannot ask for a tool
    tool = next(m for m in h.app.agent.conversation if m["role"] == "tool")
    assert "6 wickets" in tool["content"]


async def test_somebody_you_know_is_not_looked_up(make_app: MakeApp, desktop: FakeDesktop) -> None:
    """The names come from your contacts, so no stranger's page answers for a friend."""
    for text in ("who is ravi kumar", "how old is ravi", "did ravi win the match"):
        call, _ = await routed(Said(text, "model"), make_app, desktop)
        assert call is None, text


def test_bookmark_only_with_a_browser_in_front() -> None:
    keys = ("press_keys", {"app": "Brave", "keys": "ctrl+d"})
    assert front_call("bookmark this page", "Brave", browser=True, program="brave") == keys
    assert front_call("add this to my favourites", "Brave", browser=True, program="brave") == keys
    assert front_call("bookmark this page", "Word", browser=False, program="winword") is None
