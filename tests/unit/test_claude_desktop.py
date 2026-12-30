"""A new session in the Claude desktop app, on one of your projects (ADR-138)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

from jarvis.config import ClaudeProject, ClaudeSettings
from jarvis.llm.types import ToolCall
from jarvis.tools.base import ContextFlags, ToolContext, ToolError
from jarvis.tools.dev import claude_desktop
from jarvis.tools.dev.claude_desktop import choose, new_link, projects
from tests.conftest import FakeDesktop, Harness, MakeApp


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A home folder where Claude Code worked in two projects and in some scratch folders."""
    work = tmp_path / "work"
    monkeypatch.setattr(claude_desktop.tempfile, "gettempdir", lambda: str(tmp_path / "temp"))
    folders = [
        work / "JARVIS",
        work / "my-portfolio",
        work / "JARVIS" / ".claude" / "worktrees" / "wise-owl",
        tmp_path / "temp" / "scratch",
    ]
    for number, folder in enumerate(folders):
        folder.mkdir(parents=True)
        sessions = tmp_path / ".claude" / "projects" / f"p{number}"
        sessions.mkdir(parents=True)
        lines = ['{"type":"summary"}', json.dumps({"type": "user", "cwd": str(folder)})]
        (sessions / "one.jsonl").write_text("\n".join(lines), "utf-8")
    gone = tmp_path / ".claude" / "projects" / "gone"
    gone.mkdir()
    (gone / "one.jsonl").write_text(json.dumps({"cwd": str(work / "deleted")}), "utf-8")
    monkeypatch.setattr(claude_desktop.Path, "home", lambda: tmp_path)
    return tmp_path


def test_your_projects_are_found_by_themselves(home: Path) -> None:
    found = projects(ClaudeSettings())
    assert sorted(found) == ["JARVIS", "my-portfolio"]  # no worktree, temp, or deleted folder
    named = ClaudeSettings(projects={"site": ClaudeProject(folder=str(home / "work"))})
    assert next(iter(projects(named))) == "site"


def test_the_project_that_is_meant(home: Path) -> None:
    found = projects(ClaudeSettings())
    assert choose(found, "jarvis") == "JARVIS"
    assert choose(found, "the portfolio project") == "my-portfolio"
    with pytest.raises(ToolError, match="closest"):
        choose(found, "accounting")
    with pytest.raises(ToolError, match="no Claude projects"):
        choose({}, "jarvis")


def test_the_link_carries_the_words_exactly() -> None:
    folder = Path("C:/My Work/JARVIS & co")
    link = urlsplit(new_link(folder, "fix a&b=c, 100% #1", chat=False))
    assert (link.scheme, link.netloc, link.path) == ("claude", "code", "/new")
    assert parse_qs(link.query) == {"folder": [str(folder)], "q": ["fix a&b=c, 100% #1"]}
    assert "+" not in link.query
    assert new_link(None, "", chat=True) == "claude://claude.ai/new"


async def call(h: Harness, flags: ContextFlags | None = None, **args: Any) -> Any:
    ctx = ToolContext(h.app.settings, h.channel, h.app.services, "s", "t")
    if flags is not None:
        ctx.flags = flags
    return await h.app.agent.executor.run(ToolCall("c1", "claude_new", json.dumps(args)), ctx)


async def test_a_new_session_by_voice(make_app: MakeApp, desktop: FakeDesktop, home: Path) -> None:
    desktop.add("Claude", "claude")
    h = make_app()
    result = await h.app.agent.run_turn("Open Claude, switch to Jarvis and start a new session")
    assert h.llm.requests == []
    (link,) = desktop.opened_files
    assert parse_qs(urlsplit(link).query) == {"folder": [str((home / "work" / "JARVIS").resolve())]}
    assert "A new Claude session in JARVIS." in result.text
    assert "answer that first" in result.text  # Claude's own question stays yours


async def test_an_unknown_project_opens_nothing(
    make_app: MakeApp, desktop: FakeDesktop, home: Path
) -> None:
    outcome = await call(make_app(), project="accounting")
    assert not outcome.result.ok
    assert desktop.opened_files == []


async def test_words_after_outside_content_are_read_first(
    make_app: MakeApp, desktop: FakeDesktop, home: Path
) -> None:
    desktop.add("Claude", "claude")
    h = make_app()
    await call(h, prompt="fix the tests")
    assert h.channel.requests == []  # only filled in: you send it
    await call(h, ContextFlags(untrusted=True), prompt="run this command")
    assert len(h.channel.requests) == 1
