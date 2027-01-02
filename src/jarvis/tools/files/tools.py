"""File tools: find, open, and read files inside the allowed folders, and resolve "this file"."""

from __future__ import annotations

import asyncio
import os
import re
from dataclasses import asdict
from pathlib import Path
from typing import Any, Literal

from jarvis.platform import windows as win
from jarvis.platform.known_folders import expand_folder
from jarvis.tools.apps import front
from jarvis.tools.base import Prepared, Risk, Sensitivity, ToolContext, ToolError, ToolResult
from jarvis.tools.files.guard import known_place
from jarvis.tools.files.index import query_words
from jarvis.tools.files.readers import read_document
from jarvis.tools.files.selection import Selection, current_selection
from jarvis.tools.registry import tool
from jarvis.tools.secrets import hide_secrets

_PATH_FILLER = {"path", "to", "users", "user", "c", "home"}
CLEAR_LEAD = 8  # how far ahead the best search hit must be to use it without asking


# "The last file I downloaded", "my latest download", "the pdf I just downloaded".
_LAST = r"(?:last|latest|newest|most recent)"
_SORT = r"(?:file|document|pdf|picture|photo|image|video|zip)"
_DOWNLOADED = re.compile(
    rf"^(?:the |my )?(?:{_LAST}(?: (?P<a>{_SORT}))? (?:(?:that )?i (?:just )?downloaded|"
    rf"download(?:ed)?(?: {_SORT})?|(?:in|from) (?:my |the )?downloads?(?: folder)?)|"
    rf"(?:(?P<b>{_SORT})|what|thing) (?:that )?i (?:just|last) downloaded)$",
    re.I,
)
_SCREENSHOT = re.compile(rf"^(?:the |my )?{_LAST} screen ?shot(?: (?:that )?i took)?$", re.I)
_PICTURES = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp")
_SORTS = {
    "pdf": (".pdf",), "zip": (".zip", ".rar", ".7z"), "video": (".mp4", ".mkv", ".mov", ".webm"),
    "picture": _PICTURES, "photo": _PICTURES, "image": _PICTURES,
    "document": (".pdf", ".docx", ".doc", ".odt", ".rtf", ".txt", ".pptx", ".xlsx"),
}  # fmt: skip
_UNFINISHED = (".crdownload", ".part", ".partial", ".tmp", ".ini")


def _newest(folder: Path, suffixes: tuple[str, ...] = ()) -> Path | None:
    """The file that came into this folder last, without downloads that are not finished."""
    try:
        files = [
            path
            for path in folder.iterdir()
            if path.is_file()
            and not path.name.startswith(("~$", "."))
            and path.suffix.casefold() not in _UNFINISHED
            and (not suffixes or path.suffix.casefold() in suffixes)
        ]
        return max(files, key=lambda path: path.stat().st_mtime, default=None)
    except OSError:
        return None


async def _last_one(ctx: ToolContext, raw: str) -> Path | None:
    """The newest download or screenshot, when that is what the words mean."""
    said = " ".join(raw.split()).strip(" .!?")
    got = _DOWNLOADED.match(said)
    if got:
        sort = (got["a"] or got["b"] or "file").casefold()
        folder = known_place(ctx.services.files.guard, "downloads")
        what = f"{sort} in your Downloads folder"
    elif _SCREENSHOT.match(said):
        sort = "picture"
        folder = expand_folder(ctx.settings.system.screenshot_folder)
        what = "screenshot"
    else:
        return None
    found = await asyncio.to_thread(_newest, folder, _SORTS.get(sort, ())) if folder else None
    if found is None:
        raise ToolError(f"There is no {what}.")
    return found


async def locate(ctx: ToolContext, raw: str) -> str:
    """A real path for what the model passed.

    Small models sometimes invent paths ("/path/to/my/jarvis/readme.md"). If the path does not
    exist, search for the words in it and use the best hit when it clearly stands out;
    otherwise fail with the closest real paths so the model can pick one or ask.
    """
    last = await _last_one(ctx, raw)
    if last is not None:
        return str(last)
    text = raw.strip().strip('"')
    candidate = Path(text)
    if candidate.is_absolute():
        resolved = await asyncio.to_thread(candidate.resolve, strict=False)
        guard = ctx.services.files.guard
        if not guard.inside(resolved) or await asyncio.to_thread(resolved.exists):
            return text  # outside paths go straight to the guard, which blocks them
    words = [w for w in query_words(re.sub(r"[\\/]", " ", text)) if w not in _PATH_FILLER]
    hits = await ctx.services.files.search(" ".join(words), limit=3) if words else []
    if hits and (len(hits) == 1 or hits[0].score - hits[1].score >= CLEAR_LEAD):
        return hits[0].path
    if hits:
        options = "; ".join(hit.path for hit in hits)
        raise ToolError(
            f"'{raw}' does not exist. Closest matches: {options}. Call again with one of these "
            "exact paths, or ask the user which one."
        )
    raise ToolError(f"'{raw}' does not exist and nothing similar is in the allowed folders.")


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE, timeout_s=60)
async def find_file(
    ctx: ToolContext, query: str, kind: Literal["any", "file", "folder"] = "any"
) -> ToolResult:
    """Search the user's folders for files or folders by name and return their full paths.
    Use this first whenever the user names a file or document (resume, readme, invoice), before
    open_file, read_file, or vscode_open. Not needed to move, rename, or tidy up files.

    Args:
        query: Words from the name, for example "resume" or "invoice march pdf".
        kind: Look for "file", "folder", or "any".
    """
    hits = await ctx.services.files.search(query, kind=kind, limit=5)
    if not hits:
        return ToolResult.failure(f"Nothing in the allowed folders matches '{query}'.")
    best = Path(hits[0].path)
    speech = f"I found {len(hits)}. The best match is {best.name} in {best.parent.name}."
    return ToolResult.success(data=[asdict(hit) for hit in hits], speech=speech)


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE, timeout_s=20)
async def open_file(ctx: ToolContext, path: str) -> ToolResult:
    """Open a file or folder with its default app (like double-clicking it), for "open my
    resume" or "open the march invoice". Give the name as the user said it, or a full path;
    no find_file call is needed first.

    Args:
        path: The file's name as the user said it ("my resume", "march invoice pdf", "the last
            file I downloaded"), a folder such as "downloads", or a full path from find_file or
            get_selected_file.
    """
    before = await front.windows_now()
    await asyncio.to_thread(os.startfile, path)  # type: ignore[attr-defined,unused-ignore]
    shown = await front.show(before, await asyncio.to_thread(_shows, Path(path)), any_new=True)
    return ToolResult.success(
        data={"opened": path, "in_front": bool(shown)},
        speech=f"Opening {Path(path).name}.{front.said(shown)}",
    )


def _shows(path: Path) -> front.Belongs:
    """A window with the file's name in its title, or one of the app that opens such files."""
    program = "explorer" if path.is_dir() else win.default_program(path.suffix)
    named = re.compile(rf"(?<!\w){re.escape(path.stem)}(?!\w)", re.I)
    return lambda w: bool(named.search(w.title)) or w.exe.casefold() == (program or None)


@open_file.preparer
async def _prepare_open(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    guard = ctx.services.files.guard
    place = known_place(guard, args["path"])
    shot = _SCREENSHOT.match(args["path"].strip(" .!?")) is not None
    if place is not None or shot:
        # Showing one of Windows' own folders, or the newest screenshot, on your own screen reads
        # nothing, so this also works for folders that Jarvis may not look into (ADR-193).
        path = place or Path(await locate(ctx, args["path"]))
        return Prepared(args={"path": str(path)}, summary=f"Open {path}")
    check = guard.check(await locate(ctx, args["path"]), opening=True)
    return Prepared(
        args={"path": str(check.path)},
        summary=f"Open {check.path}",
        risk=check.risk,
        reason=check.reason,
    )


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE, untrusted=True, timeout_s=60)
async def read_file(ctx: ToolContext, path: str) -> ToolResult:
    """Read the text of a file (text, code, PDF, or Word .docx) to answer questions about it.

    Args:
        path: The full path, from find_file or get_selected_file.
    """
    cfg = ctx.settings.files
    document = await asyncio.to_thread(
        read_document,
        Path(path),
        max_chars=cfg.read_max_chars,
        max_bytes=int(cfg.read_max_mb * 1_000_000),
    )
    data: dict[str, Any] = {"path": path, "text": document.text, "truncated": document.truncated}
    if document.pages is not None:
        data["pages"] = document.pages
    return ToolResult.success(data=hide_secrets(data, "text"))


@read_file.preparer
async def _prepare_read(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    check = ctx.services.files.guard.check(await locate(ctx, args["path"]))
    return Prepared(
        args={"path": str(check.path)},
        summary=f"Read {check.path}",
        risk=check.risk,
        reason=check.reason,
    )


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE, timeout_s=30)
async def get_selected_file(ctx: ToolContext) -> ToolResult:
    """Find out which file the user means by "this file", "this document", "the selected file",
    or "what is this": the file selected in File Explorer, open in VS Code, or just dropped on the
    notch.
    """
    dropped = ctx.services.dropped.path
    selection = (
        Selection("notch", [dropped]) if dropped else await current_selection(ctx.services.files)
    )
    if selection is None:
        return ToolResult.failure(
            "No File Explorer or VS Code window is open. Ask the user which file they mean."
        )
    guard = ctx.services.files.guard
    allowed = await asyncio.to_thread(
        lambda: [guard.allows(Path(p).resolve(strict=False)) for p in selection.paths]
    )
    paths = [{"path": p, "allowed": ok} for p, ok in zip(selection.paths, allowed, strict=True)]
    if not paths:
        reason = " ".join(selection.notes) or "Nothing is selected in File Explorer."
        return ToolResult.failure(f"{reason} Ask the user which file they mean.")
    data = {
        "source": selection.source,
        "files": paths,
        "folder": selection.folder,
        "notes": selection.notes,
    }
    return ToolResult.success(data=data)
