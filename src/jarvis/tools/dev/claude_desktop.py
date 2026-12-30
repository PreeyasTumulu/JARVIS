"""A new session in the Claude desktop app, on one of your projects (ADR-138).

Anthropic documents links for the app: `claude://code/new?folder=...&q=...` starts a Claude Code
session in a folder, and `claude://claude.ai/new?q=...` a chat, each with the text filled in and
not sent. Claude asks whether a link may use a folder, every time. That question is Claude's
own safety check, so Jarvis never answers it: you do, or you say what to click.

Your projects are found by themselves: Claude Code keeps a folder of sessions for each one, and
the first lines of a session say where it worked. `[claude.projects]` names come first.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

from rapidfuzz import fuzz, process

from jarvis.config import ClaudeSettings
from jarvis.platform.known_folders import expand_folder
from jarvis.tools.apps import front
from jarvis.tools.base import Prepared, Risk, Sensitivity, ToolContext, ToolError, ToolResult
from jarvis.tools.dev.claude_code import MAX_PROMPT_CHARS
from jarvis.tools.registry import tool

CODE_URL = "claude://code/new"
CHAT_URL = "claude://claude.ai/new"
MATCH = 84
HEAD_BYTES = 64 * 1024  # where a session file names its folder
MAX_PROJECTS = 40
_FILLER = re.compile(r"\b(?:my|the|project|folder|repo|repository|app|code)\b")


def _worked_in(sessions: Path) -> tuple[float, Path] | None:
    """When a project was last used, and its folder, from its newest session."""
    try:
        files = sorted(sessions.glob("*.jsonl"), key=lambda f: f.stat().st_mtime, reverse=True)
        for path in files[:3]:
            with path.open("rb") as handle:
                head = handle.read(HEAD_BYTES).decode("utf-8", "replace")
            for line in head.splitlines():
                if '"cwd"' not in line:
                    continue
                try:
                    folder = Path(str(json.loads(line).get("cwd") or ""))
                except (ValueError, AttributeError):
                    continue  # the last line may be cut off
                if folder.is_absolute():
                    return path.stat().st_mtime, folder
    except OSError:
        return None
    return None


def _is_scratch(folder: Path) -> bool:
    """Temporary folders and worktrees: Claude worked there, but they are no project of yours."""
    parts = {part.casefold() for part in folder.parts}
    temp = Path(tempfile.gettempdir()).resolve()
    return "worktrees" in parts or folder.is_relative_to(temp) or folder == Path.home()


def projects(settings: ClaudeSettings, home: Path | None = None) -> dict[str, Path]:
    """Name to folder: those in config, then where Claude Code has worked, newest first."""
    found = {name: expand_folder(p.folder).resolve() for name, p in settings.projects.items()}
    root = (home or Path.home()) / ".claude" / "projects"
    try:
        used = [_worked_in(entry) for entry in root.iterdir() if entry.is_dir()]
    except OSError:
        used = []
    for _when, folder in sorted((u for u in used if u is not None), reverse=True):
        if len(found) >= MAX_PROJECTS:
            break
        if folder in found.values() or _is_scratch(folder) or not folder.is_dir():
            continue
        name = folder.name
        if name.casefold() in {known.casefold() for known in found}:
            name = f"{folder.parent.name} {folder.name}"
        found.setdefault(name, folder)
    return {name: folder for name, folder in found.items() if folder.is_dir()}


def _plain(name: str) -> str:
    words = re.sub(r"[^\w\s]|_", " ", name.casefold())
    return " ".join(_FILLER.sub(" ", words).split()) or " ".join(words.split())


def choose(found: dict[str, Path], spoken: str) -> str:
    """The project that is meant. ToolError with the closest names when that is not clear."""
    if not found:
        raise ToolError("I know no Claude projects yet. Open one in Claude first.")
    wanted = _plain(spoken)
    names = {name: _plain(name) for name in found}
    exact = [n for n, plain in names.items() if plain.replace(" ", "") == wanted.replace(" ", "")]
    if exact:
        return exact[0]  # the one used last, when two folders have the same name
    ranked = process.extract(wanted, names, scorer=fuzz.WRatio, limit=3)
    if not ranked or ranked[0][1] < MATCH:
        close = ", ".join(str(name) for _plain_name, _score, name in ranked)
        raise ToolError(f"No Claude project is called '{spoken}'. The closest: {close}.")
    if len(ranked) > 1 and ranked[0][1] - ranked[1][1] < 3:
        raise ToolError(
            f"'{spoken}' could be {ranked[0][2]} or {ranked[1][2]}. Ask the user which one."
        )
    return str(ranked[0][2])


def new_link(folder: Path | None, prompt: str, *, chat: bool) -> str:
    fields = {"folder": str(folder)} if folder is not None else {}
    if prompt:
        fields["q"] = prompt
    query = urlencode(fields, quote_via=quote)  # a space as %20: Claude would show a plus sign
    return (CHAT_URL if chat else CODE_URL) + (f"?{query}" if query else "")


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE, timeout_s=30)
async def claude_new(
    ctx: ToolContext, project: str = "", prompt: str = "", chat: bool = False
) -> ToolResult:
    """Start a new session in the Claude desktop app, on one of the user's projects: "open Claude,
    switch to jarvis and start a new session", "new Claude chat". A prompt is filled in, and the
    user sends it. Plain "open Claude" is open_app; to give Claude Code work, use claude_ask.

    Args:
        project: The project as the user said it, for example "jarvis". Empty for none.
        prompt: What to fill in for Claude, only if the user said it.
        chat: True for an ordinary chat instead of a coding session.
    """
    folder = projects(ctx.settings.claude).get(project) if project else None
    if project and folder is None:
        raise ToolError(f"The folder of {project} is gone.")
    before = await front.windows_now()
    try:
        await asyncio.to_thread(os.startfile, new_link(folder, prompt, chat=chat))
    except OSError as exc:
        raise ToolError("The Claude desktop app is not installed.") from exc
    shown = await front.show(
        before,
        lambda window: window.exe.casefold() == "claude",
        wait_s=ctx.settings.apps.open_wait_s,
    )
    if shown is None:
        raise ToolError("Claude did not show a window.")
    what = "chat" if chat else "session"
    where = f" in {project}" if project else ""
    said = f"A new Claude {what}{where}."
    if prompt:
        said += " Your words are filled in; say send it, or press Enter."
    if project:
        said += " Claude asks if it may use that folder, so answer that first."
    return ToolResult.success(
        data={"project": project or None, "kind": what, "filled_in": bool(prompt)},
        speech=said + front.said(shown),
    )


@claude_new.preparer
async def _prepare_new(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    if not ctx.settings.claude.enabled:
        raise ToolError("Claude control is off ([claude] enabled).")
    prompt = str(args.get("prompt") or "").strip()
    if len(prompt) > MAX_PROMPT_CHARS:
        raise ToolError(f"That prompt is longer than {MAX_PROMPT_CHARS} characters.")
    spoken = str(args.get("project") or "").strip()
    name = ""
    if spoken:
        found = await asyncio.to_thread(projects, ctx.settings.claude)
        name = choose(found, spoken)
    chat = bool(args.get("chat")) and not name
    pinned = {"project": name, "prompt": prompt, "chat": chat}
    summary = f"Start a new Claude {'chat' if chat else 'session'}"
    summary += f" in {name}" if name else ""
    if not prompt:
        return Prepared(pinned, summary)
    summary += f' with "{prompt if len(prompt) <= 300 else prompt[:297] + "..."}" filled in'
    if ctx.flags.untrusted:
        return Prepared(
            pinned, summary, Risk.CONFIRM, "outside content is in this conversation, so read it"
        )
    return Prepared(pinned, summary)
