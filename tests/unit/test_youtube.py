"""Videos on YouTube in your own browser: which one is meant, playing it, and its player
(ADR-144, ADR-145)."""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any

import pytest

from jarvis.core.watching import play_call, player_call
from jarvis.platform.media import MediaState
from jarvis.platform.web_page import Link, Player, Tab
from jarvis.platform.windows import WindowInfo
from jarvis.tools.base import ToolContext, ToolError
from jarvis.tools.web import tabs, youtube
from tests.conftest import FakeDesktop, FakeWeb, Harness, MakeApp, ToolCall, fake_apps

CTRL, SHIFT = 0x11, 0x10


def watch(video: str, extra: str = "") -> str:
    return f"https://www.youtube.com/watch?v={video:_<11}{extra}"


def link(name: str, video: str, length: str = "12 minutes, 3 seconds", **more: Any) -> Link:
    return Link(f"{name} {length}".strip(), watch(video), id="video-title", **more)


RAIN = link("Rain sounds for sleep", "rain", "10 hours")
HOLES = link("Black holes, explained", "holes")
LOFI = link("Lofi beats to study to", "lofi", "1 hour, 1 minute")
PAGE = [
    Link("YouTube Home", "https://www.youtube.com/"),
    Link("Rain sounds for sleep", watch("rain")),  # the picture, before the title
    RAIN,
    Link("Buy this now", "https://www.googleadservices.com/pagead/aclk?x=1", id="video-title"),
    Link("Mix - Rain", watch("mixed", "&list=RDmixed"), id="video-title"),
    HOLES,
    link("Hidden in a row", "hidden", beside=True),
    LOFI,
]


async def call(h: Harness, tool: str, **args: Any) -> Any:
    ctx = ToolContext(h.app.settings, h.channel, h.app.services, "s", "t")
    return await h.app.agent.executor.run(ToolCall("c1", tool, json.dumps(args)), ctx)


@pytest.fixture
def app(make_app: MakeApp, monkeypatch: pytest.MonkeyPatch) -> Harness:
    monkeypatch.setattr(tabs, "default_browser", lambda: "brave")
    h = make_app()
    cfg = h.app.settings.apps
    h.app.services.apps = fake_apps(
        "Brave", "Google Chrome", "Notepad", aliases=cfg.aliases, process_names=cfg.process_names
    )
    return h


@pytest.fixture
def page(desktop: FakeDesktop) -> WindowInfo:
    """YouTube in Brave, in front, with a list of videos."""
    window = desktop.add("YouTube - Brave", "brave")
    desktop.foreground = window.hwnd
    desktop.addresses[window.hwnd] = "https://www.youtube.com/"
    desktop.links[window.hwnd] = PAGE
    return window


@pytest.fixture
def video(desktop: FakeDesktop) -> WindowInfo:
    """A video that plays in Brave, in front."""
    window = desktop.add("Rain sounds for sleep - YouTube - Brave", "brave")
    desktop.foreground = window.hwnd
    desktop.addresses[window.hwnd] = watch("rain")
    desktop.players[window.hwnd] = Player(
        True, False, False, False, "1 Minutes 5 Seconds of 9 Minutes 0 Seconds"
    )
    return window


def opens(desktop: FakeDesktop, monkeypatch: pytest.MonkeyPatch, player: Player | None) -> None:
    """The default browser: a page that is opened gets a window with that address."""

    def open_page(url: str) -> bool:
        desktop.urls.append(url)
        window = desktop.add("Something - YouTube - Brave", "brave")
        desktop.windows.insert(0, desktop.windows.pop())  # Windows lists the front one first
        desktop.addresses[window.hwnd] = url
        desktop.links[window.hwnd] = PAGE
        if player is not None:
            desktop.players[window.hwnd] = player
        return True

    monkeypatch.setattr("webbrowser.open", open_page)


def results(web: FakeWeb, *ids: str) -> None:
    """A results page as YouTube sends it, an advert and a mix among the videos."""
    found: list[dict[str, Any]] = [{"videoRenderer": {"videoId": f"{i:_<11}"}} for i in ids]
    found.insert(1, {"adSlotRenderer": {"promoted": {"videoId": "advert_____"}}})
    found.insert(1, {"radioRenderer": {"videoId": "mix________"}})
    data = json.dumps({"contents": {"list": [{"itemSectionRenderer": {"contents": found}}]}})
    html = f"<html><script>var ytInitialData = {data};</script><p>After</p></html>"
    web.route("www.youtube.com/results", content=html, headers={"content-type": "text/html"})


# Which links are videos


def test_the_videos_on_a_page_leave_out_adverts_mixes_and_hidden_ones() -> None:
    assert youtube.videos(PAGE) == [RAIN, HOLES, LOFI]


def test_a_live_stream_has_no_length_and_still_counts() -> None:
    live = Link("Jazz radio live", watch("live"), id="video-title")
    beside_a_video = Link("Next up", watch("next"), kind="ytLockupMetadataViewModelTitle x")
    picture = Link("4:01", watch("next"))
    assert youtube.videos([live, picture, beside_a_video]) == [live, beside_a_video]


@pytest.mark.parametrize(
    ("address", "video"),
    [
        ("https://www.youtube.com/watch?v=abcdefghijk&t=10", "abcdefghijk"),
        ("https://m.youtube.com/watch?v=abcdefghijk", "abcdefghijk"),
        ("https://www.youtube.com/shorts/abcdefghijk", ""),
        ("https://www.youtube.com.evil.example/watch?v=abcdefghijk", ""),
        ("https://www.youtube.com/watch?v=<script>", ""),
        ("", ""),
    ],
)
def test_the_video_in_an_address(address: str, video: str) -> None:
    assert youtube.video_id(address) == video


def test_first_is_the_first_you_can_see() -> None:
    passed = [replace(RAIN, visible=False), HOLES, LOFI]
    assert youtube.at(passed, 1) == HOLES
    assert youtube.at(passed, 2) == LOFI
    assert youtube.at(passed, -1) == LOFI
    with pytest.raises(ToolError, match="only 2 videos"):
        youtube.at(passed, 3)


# Playing


async def test_the_second_video_plays_in_the_same_tab(
    app: Harness, page: WindowInfo, desktop: FakeDesktop
) -> None:
    outcome = await call(app, "play_youtube", position=2)
    assert outcome.result.ok, outcome.result.error
    assert desktop.pressed == [HOLES.name]
    assert desktop.urls == []
    assert outcome.result.speech == "Playing the second video."
    assert outcome.result.data == {
        "played": "the second video",
        "from": "the page",
        "checked": True,
        "position": 2,
    }
    assert app.channel.requests == []


async def test_part_of_a_title_plays_that_video(
    app: Harness, page: WindowInfo, desktop: FakeDesktop
) -> None:
    outcome = await call(app, "play_youtube", query="black holes")
    assert desktop.pressed == [HOLES.name]
    assert outcome.result.speech == "Playing black holes."


async def test_no_title_from_the_page_is_in_an_answer(
    app: Harness, page: WindowInfo, desktop: FakeDesktop
) -> None:
    """A title is written by a stranger and says what you watch."""
    for args in ({"position": 1}, {"query": "beats study"}):
        outcome = await call(app, "play_youtube", **args)
        said = json.dumps(outcome.result.data) + outcome.result.speech
        assert "Rain sounds" not in said
        assert "Lofi beats to study to" not in said


async def test_what_is_not_on_the_page_is_looked_up(
    app: Harness,
    page: WindowInfo,
    desktop: FakeDesktop,
    web: FakeWeb,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    opens(desktop, monkeypatch, Player(playing=True))
    results(web, "one", "two")
    outcome = await call(app, "play_youtube", query="how to tie a tie")
    assert desktop.pressed == []
    assert desktop.urls == [watch("one")]
    assert web.requests[0].url.params["search_query"] == "how to tie a tie"
    assert outcome.result.speech == "Playing how to tie a tie on YouTube."


async def test_the_second_result_of_a_search(
    app: Harness, desktop: FakeDesktop, web: FakeWeb, monkeypatch: pytest.MonkeyPatch
) -> None:
    opens(desktop, monkeypatch, Player(playing=True))
    results(web, "one", "two")
    outcome = await call(app, "play_youtube", query="lofi", position=2)
    assert desktop.urls == [watch("two")]
    assert outcome.result.speech == "Playing the second video for lofi."
    outcome = await call(app, "play_youtube", query="lofi", position=3)
    assert outcome.result.error == "YouTube found only 2 videos for lofi."


async def test_a_browser_that_was_named_gets_the_video(
    app: Harness, desktop: FakeDesktop, web: FakeWeb
) -> None:
    desktop.add("News - Google Chrome", "chrome")
    results(web, "one")
    outcome = await call(app, "play_youtube", query="lofi", browser="chrome")
    assert desktop.pages == [("chrome", watch("one"))]
    assert desktop.urls == []
    # The fake opens no page, so nothing says that it plays, and Jarvis does not claim it.
    assert outcome.result.speech == "I opened lofi on YouTube. If it isn't playing yet, say play."


async def test_a_paused_video_is_started(
    app: Harness, desktop: FakeDesktop, web: FakeWeb, monkeypatch: pytest.MonkeyPatch
) -> None:
    opens(desktop, monkeypatch, Player(playing=False))
    results(web, "one")
    outcome = await call(app, "play_youtube", query="lofi")
    assert desktop.buttons == ["play"]  # once
    assert outcome.result.data["checked"] is True


async def test_music_that_plays_is_paused_first(
    app: Harness, page: WindowInfo, desktop: FakeDesktop
) -> None:
    desktop.playing = MediaState("Spotify", "paused", "x", "y")
    await call(app, "play_youtube", position=1)
    assert desktop.media == []
    desktop.playing = MediaState("Spotify", "playing", "x", "y")
    await call(app, "play_youtube", position=1)
    assert desktop.media == ["pause"]


async def test_when_youtube_changes_its_page_you_get_the_results(
    app: Harness, desktop: FakeDesktop, web: FakeWeb
) -> None:
    web.route("www.youtube.com/results", content="<html>new</html>")
    outcome = await call(app, "play_youtube", query="lofi")
    assert desktop.urls == ["https://www.youtube.com/results?search_query=lofi"]
    assert "here are YouTube's results for lofi" in outcome.result.speech


async def test_the_first_video_with_youtube_closed_opens_it(
    app: Harness, desktop: FakeDesktop, monkeypatch: pytest.MonkeyPatch
) -> None:
    opens(desktop, monkeypatch, None)
    outcome = await call(app, "play_youtube", position=1)
    assert desktop.urls == ["https://www.youtube.com"]
    assert desktop.pressed == [RAIN.name]
    assert outcome.result.speech == "Playing the first video."


async def test_a_youtube_tab_behind_another_tab_is_shown(
    app: Harness, desktop: FakeDesktop
) -> None:
    window = desktop.add("Mail - Brave", "brave")
    desktop.tabs[window.hwnd] = [Tab("Mail", True), Tab("(3) YouTube")]
    desktop.links[window.hwnd] = PAGE
    outcome = await call(app, "play_youtube", position=-1)
    assert desktop.tabs[window.hwnd][1].selected
    assert desktop.pressed == [LOFI.name]
    assert outcome.result.speech == "Playing the last video."


async def test_a_page_without_videos_says_so(
    app: Harness, page: WindowInfo, desktop: FakeDesktop
) -> None:
    desktop.links[page.hwnd] = PAGE[:1]
    outcome = await call(app, "play_youtube", position=1)
    assert outcome.result.error == "I can't see any videos on that YouTube page."


async def test_nothing_is_pressed_in_a_window_that_lost_the_front(
    app: Harness, page: WindowInfo, desktop: FakeDesktop
) -> None:
    desktop.refuse_focus = True
    desktop.foreground = 1
    outcome = await call(app, "play_youtube", position=1)
    assert not outcome.result.ok
    assert desktop.pressed == []


async def test_a_call_with_nothing_to_play_asks(app: Harness) -> None:
    outcome = await call(app, "play_youtube")
    assert outcome.result.error == "Ask the user which video to play."


# The player


async def test_a_button_that_is_that_way_already_is_left_alone(
    app: Harness, video: WindowInfo, desktop: FakeDesktop
) -> None:
    outcome = await call(app, "video_control", action="full_screen")
    assert desktop.buttons == ["full screen"]
    assert outcome.result.speech == "Full screen."
    outcome = await call(app, "video_control", action="full_screen")
    assert desktop.buttons == ["full screen"]
    assert outcome.result.data == {"action": "full_screen", "checked": True}
    await call(app, "video_control", action="exit_full_screen")
    assert desktop.buttons == ["full screen", "full screen"]


async def test_captions_that_do_not_exist(
    app: Harness, video: WindowInfo, desktop: FakeDesktop
) -> None:
    await call(app, "video_control", action="captions_on")
    assert desktop.players[video.hwnd].captions is True
    desktop.players[video.hwnd] = replace(desktop.players[video.hwnd], captions=None)
    outcome = await call(app, "video_control", action="captions_on")
    assert outcome.result.error == "This video has no captions."


def seeks(desktop: FakeDesktop, monkeypatch: pytest.MonkeyPatch, at: str) -> None:
    """A player that goes to this place when a key arrives."""

    def press(mods: Any, vk: int) -> None:
        desktop.keys.append((tuple(mods), vk))
        now = desktop.players[desktop.foreground]
        desktop.players[desktop.foreground] = replace(now, place=at)

    monkeypatch.setattr("jarvis.platform.sendinput.press_combo", press)


async def test_back_thirty_seconds(
    app: Harness, video: WindowInfo, desktop: FakeDesktop, monkeypatch: pytest.MonkeyPatch
) -> None:
    seeks(desktop, monkeypatch, "0 Minutes 35 Seconds of 9 Minutes 0 Seconds")
    outcome = await call(app, "video_control", action="back", amount=30)
    assert desktop.buttons == ["focus"]  # never a key into a comment
    assert desktop.keys == [((), ord("J"))] * 3
    assert outcome.result.speech == "Went back 30 seconds."
    assert outcome.result.data["checked"] is True


async def test_a_video_that_does_not_follow_is_not_called_done(
    app: Harness, video: WindowInfo
) -> None:
    outcome = await call(app, "video_control", action="forward", amount=60)
    assert not outcome.result.ok
    assert "the video did not follow" in outcome.result.error


async def test_a_speed_is_counted_from_the_slowest(
    app: Harness, video: WindowInfo, desktop: FakeDesktop
) -> None:
    outcome = await call(app, "video_control", action="speed", amount=1.5)
    slower = [k for k in desktop.keys if k[1] == 0xBC]
    faster = [k for k in desktop.keys if k[1] == 0xBE]
    assert (len(slower), len(faster)) == (15, 5)  # 0.25, then five steps of 0.25
    assert {k[0] for k in desktop.keys} == {(SHIFT,)}
    assert outcome.result.speech == "Playing at 1.5 times the speed."
    assert outcome.result.data["checked"] is False  # the page does not say
    outcome = await call(app, "video_control", action="speed", amount=3)
    assert "between 0.25 and 2" in outcome.result.error


async def test_no_video_no_keys(app: Harness, page: WindowInfo, desktop: FakeDesktop) -> None:
    outcome = await call(app, "video_control", action="forward")
    assert outcome.result.error == "There is no video open on that YouTube page."
    desktop.windows.clear()
    outcome = await call(app, "video_control", action="forward")
    assert outcome.result.error == "No YouTube video is open."
    assert desktop.keys == []


@pytest.mark.parametrize(
    ("action", "amount", "keys"),
    [
        ("forward", 0, ["l"]),
        ("forward", 5, ["right"]),
        ("forward", 25, ["l", "l", "right"]),
        ("back", 60, ["j"] * 6),
        ("restart", 0, ["0"]),
        ("faster", 0, ["shift+period"]),
        ("slower", 0, ["shift+comma"]),
    ],
)
def test_the_keys_of_the_player(action: str, amount: float, keys: list[str]) -> None:
    assert youtube.keys_for(action, amount) == keys


@pytest.mark.parametrize(
    ("action", "seconds", "before", "after", "followed"),
    [
        ("forward", 30, "1 Minutes 0 Seconds of 9 Minutes 0 Seconds",
         "1 Minutes 31 Seconds of 9 Minutes 0 Seconds", True),
        ("forward", 30, "1 Minutes 0 Seconds of 9 Minutes 0 Seconds",
         "1 Minutes 1 Seconds of 9 Minutes 0 Seconds", False),  # it only played on
        ("forward", 60, "8 Minutes 50 Seconds of 9 Minutes 0 Seconds",
         "9 Minutes 0 Seconds of 9 Minutes 0 Seconds", True),  # the end
        ("back", 30, "0 Minutes 10 Seconds of 9 Minutes 0 Seconds",
         "0 Minutes 1 Seconds of 9 Minutes 0 Seconds", True),  # the start
        ("back", 10, "1 Hours 0 Minutes 5 Seconds of 2 Hours 0 Minutes 0 Seconds",
         "0 Hours 59 Minutes 56 Seconds of 2 Hours 0 Minutes 0 Seconds", True),
        ("restart", 10, "1 Minutes 0 Seconds of 9 Minutes 0 Seconds",
         "0 Minutes 0 Seconds of 9 Minutes 0 Seconds", True),
        ("forward", 10, "", "", None),
    ],
)  # fmt: skip
def test_whether_the_video_followed(
    action: str, seconds: int, before: str, after: str, followed: bool | None
) -> None:
    assert youtube.moved(action, seconds, before, after) is followed


# What people say


@pytest.mark.parametrize(
    ("said", "youtube_in_front", "args"),
    [
        ("play the first video", False, {"position": 1}),
        ("Play the 2nd video.", False, {"position": 2}),
        ("play the last video on this page", False, {"position": -1}),
        ("play video number three", False, {"position": 3}),
        ("click on the second video", False, {"position": 2}),
        ("open the third result", True, {"position": 3}),
        ("open the third result", False, None),
        ("play the second one", True, {"position": 2}),
        ("play the second one", False, None),
        ("play the video about black holes", False, {"query": "black holes"}),
        ("play the video called Never Gonna Give You Up", False,
         {"query": "Never Gonna Give You Up"}),
        ("play the video with rain in the title", False, {"query": "rain"}),
        ("play the MrBeast video", False, {"query": "MrBeast"}),
        ("play lofi beats on YouTube", False, {"query": "lofi beats"}),
        ("play me some jazz on youtube please", False, {"query": "jazz"}),
        ("open YouTube and play lofi beats", False, {"query": "lofi beats"}),
        ("open YouTube and play the first video", False, {"position": 1}),
        ("go to youtube, play the second one", False, {"position": 2}),
        ("search YouTube for lofi and play the first one", False,
         {"query": "lofi", "position": 1}),
        ("search for lofi on youtube and play the second video", False,
         {"query": "lofi", "position": 2}),
        ("search for lofi and play the first one", True, {"query": "lofi", "position": 1}),
        ("search for lofi and play the first one", False, None),
        ("play black holes explained", True, {"query": "black holes explained"}),
        ("play black holes explained", False, None),
        ("play it", True, None),
        ("play the video", True, None),
        ("play some music", True, None),
        ("play lofi on spotify", True, None),
        ("play my workout playlist", True, None),  # Spotify's, as before
        ("find the invoice in downloads and open it", True, None),
        ("find the invoice and open it", True, None),
        ("play the first video in my downloads", True, None),
        ("play my holiday video from my files", True, None),
        ("what is the first video on youtube", True, None),
    ],
)  # fmt: skip
def test_what_you_say_about_a_video(
    said: str, youtube_in_front: bool, args: dict[str, Any] | None
) -> None:
    expected = None if args is None else ("play_youtube", args)
    assert play_call(said, youtube=youtube_in_front) == expected


@pytest.mark.parametrize(
    ("said", "args"),
    [
        ("go back 30 seconds", {"action": "back", "amount": 30}),
        ("skip ahead a minute", {"action": "forward", "amount": 60}),
        ("skip 10 seconds", {"action": "forward", "amount": 10}),
        ("fast forward", {"action": "forward"}),
        ("rewind", {"action": "back"}),
        ("rewind a bit", {"action": "back"}),
        ("full screen", {"action": "full_screen"}),
        ("make it full screen", {"action": "full_screen"}),
        ("exit full screen", {"action": "exit_full_screen"}),
        ("turn on captions", {"action": "captions_on"}),
        ("turn the subtitles off", {"action": "captions_off"}),
        ("mute the video", {"action": "mute"}),
        ("theater mode", {"action": "theater"}),
        ("start over", {"action": "restart"}),
        ("play it from the beginning", {"action": "restart"}),
        ("speed it up", {"action": "faster"}),
        ("slow down", {"action": "slower"}),
        ("play it at 1.5 speed", {"action": "speed", "amount": 1.5}),
        ("double speed", {"action": "speed", "amount": 2}),
        ("normal speed", {"action": "speed", "amount": 1}),
        ("2x", {"action": "speed", "amount": 2}),
        ("go back", None),  # a page
        ("go forward", None),
        ("go ahead", None),  # a yes
        ("go ahead 20 seconds", {"action": "forward", "amount": 20}),
        ("go back to the inbox", None),
        ("skip the meeting", None),
        ("2", None),
        ("mute", None),  # the PC
    ],
)
def test_what_you_say_to_the_player(said: str, args: dict[str, Any] | None) -> None:
    expected = None if args is None else ("video_control", args)
    assert player_call(said, said) == expected


@pytest.mark.parametrize(
    ("said", "tool"),
    [
        ("play the second video", "play_youtube"),
        ("play black holes", "play_youtube"),
        ("go back ten seconds", "video_control"),
        ("next video", "media_control"),
    ],
)
async def test_your_words_reach_the_tool_without_the_model(
    app: Harness,
    video: WindowInfo,
    desktop: FakeDesktop,
    monkeypatch: pytest.MonkeyPatch,
    said: str,
    tool: str,
) -> None:
    desktop.links[video.hwnd] = PAGE
    desktop.playing = MediaState("Brave", "playing", "x", "y")
    seeks(desktop, monkeypatch, "0 Minutes 55 Seconds of 9 Minutes 0 Seconds")
    await app.app.agent.run_turn(said)
    assert app.audit()[0]["tool"] == tool
    assert app.llm.requests == []


async def test_in_another_window_the_same_words_are_not_about_a_video(
    app: Harness, video: WindowInfo, desktop: FakeDesktop
) -> None:
    """The video is still open, behind Notepad."""
    desktop.add("Notes - Notepad", "notepad")
    desktop.windows.reverse()
    for said in ("go back ten seconds", "play black holes", "full screen"):
        await app.app.agent.run_turn(said)
    assert not {row["tool"] for row in app.audit()} & {"play_youtube", "video_control"}
