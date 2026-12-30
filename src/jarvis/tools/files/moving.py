"""Move, rename, and group files, make folders, and put everything back (ADR-157).

- Everything goes through the folder guard: only inside the allowed folders, on both ends, never
  a file that looks like a secret, and never one of the allowed folders itself.
- Nothing is ever deleted or overwritten. When the name is taken, the file that moves gets
  " (2)" behind its own.
- Moving asks first and says how many files, from where, and to where. What you say yes to is the
  list of files, not the words you used for it.
- What moves is written down before the first file goes, and afterwards only what really went, so
  that `undo_files` can put it back, also tomorrow, and never touches a file of somebody else.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import mimetypes
import os
import re
import shutil
import stat
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from jarvis.core.steps import tell
from jarvis.platform.known_folders import known_folder
from jarvis.tools.base import Prepared, Risk, Sensitivity, ToolContext, ToolError, ToolResult
from jarvis.tools.files.guard import FileGuard
from jarvis.tools.files.index import normalize
from jarvis.tools.files.selection import current_selection
from jarvis.tools.files.tools import locate
from jarvis.tools.registry import tool

log = logging.getLogger(__name__)

MAX_FILES = 300
KEPT_MOVES = 20
NAMED = 3  # files named in the question, the rest are counted
OTHER_DRIVE = 17  # ERROR_NOT_SAME_DEVICE: Windows cannot rename across drives
IN_USE = (32, 33)  # ERROR_SHARING_VIOLATION, ERROR_LOCK_VIOLATION
REASON = "it moves files of yours"

_PLACES = ("documents", "desktop", "downloads", "pictures", "music", "videos")
_BAD_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = re.compile(r"^(?:con|prn|aux|nul|com\d|lpt\d)(?:\..*)?$", re.I)
# Not finished, or not yours to move: downloads in progress, Office's lock files, shortcuts.
_LEAVE = re.compile(r"^(?:~\$|\.)|\.(?:crdownload|part|partial|tmp|download|ini|lnk|url)$", re.I)

KINDS: dict[str, tuple[str, ...]] = {
    "Pictures": (
        ".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".heic", ".tif", ".tiff", ".svg",
    ),
    "Documents": (".pdf", ".doc", ".docx", ".txt", ".odt", ".rtf", ".md", ".epub"),
    "Spreadsheets": (".xlsx", ".xlsm", ".xls", ".csv", ".ods"),
    "Presentations": (".pptx", ".ppt", ".odp"),
    "Videos": (".mp4", ".mkv", ".mov", ".avi", ".webm", ".wmv", ".m4v"),
    "Music": (".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".opus", ".wma"),
    "Archives": (".zip", ".rar", ".7z", ".tar", ".gz", ".iso"),
    "Programs": (".exe", ".msi", ".msix", ".appx", ".apk"),
}  # fmt: skip
_SAID: dict[str, tuple[str, ...]] = {
    "pdf": (".pdf",),
    "word": (".doc", ".docx"),
    "text": (".txt", ".md"),
    "picture": KINDS["Pictures"], "photo": KINDS["Pictures"], "image": KINDS["Pictures"],
    "document": KINDS["Documents"], "spreadsheet": KINDS["Spreadsheets"],
    "excel": KINDS["Spreadsheets"], "presentation": KINDS["Presentations"],
    "powerpoint": KINDS["Presentations"], "video": KINDS["Videos"], "movie": KINDS["Videos"],
    "song": KINDS["Music"], "music": KINDS["Music"], "audio": KINDS["Music"],
    "zip": KINDS["Archives"], "archive": KINDS["Archives"], "installer": KINDS["Programs"],
    "program": KINDS["Programs"],
}  # fmt: skip
_KIND = (
    r"(?P<kind>pdfs?|word|text|pictures?|photos?|images?|screenshots?|documents?|spreadsheets?|"
    r"excel|presentations?|powerpoints?|videos?|movies?|songs?|music|audio|zips?|archives?|"
    r"installers?|programs?|everything|files?|\.?[a-z0-9]{2,4}(?= files?\b))"
)
_GROUP = re.compile(
    rf"^(?:(?:all|every|each|any|of|the|my)\s+)*{_KIND}(?:\s+(?:files?|documents?))?"
    r"(?:\s+(?:in|on|from|inside|of)\s+(?:my\s+|the\s+)?(?P<folder>.+?))?$",
    re.I,
)
_NAMED = re.compile(  # "all invoices in Downloads": by what their names say
    r"^(?:all|every)\s+(?:of\s+)?(?:the\s+|my\s+)?(?P<kind>.+?)(?:\s+files?)?"
    r"\s+(?:in|on|from|inside)\s+(?:my\s+|the\s+)?(?P<folder>.+)$",
    re.I,
)
_MANY = re.compile(r"^(?:all|every|each|any|the|my)\b|s\b|^everything\b", re.I)
_SELECTED = re.compile(
    r"^(?:(?:all )?(?:the |my )?selected(?: files?| ones?| items?| folders?)?|selection|"
    r"th(?:is|ese|at|ose)(?: files?| ones?| folders?| documents?)?|it|them|"
    r"(?:the )?(?:files?|ones?|folders?|what) (?:that )?(?:i|i've|i have) (?:have )?selected)$",
    re.I,
)
_WHEN = re.compile(
    r"\s*\b(?:(?:from|of|made|saved|downloaded)\s+)*(?P<when>today|yesterday|"
    r"(?P<which>this|last)\s+(?P<unit>week|month|year)|"
    r"(?P<age>older|newer)\s+than\s+(?P<n>\d+|a|an|one|two|three|six)\s+"
    r"(?P<span>day|week|month|year)s?)\b",
    re.I,
)
_NUMBERS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "six": 6}
_DAYS = {"day": 1, "week": 7, "month": 30, "year": 365}
_NEW_FOLDER = re.compile(
    r"^(?:(?P<new>a new|a|another|new)\s+)?(?:folder|directory)\s+(?:called|named)?\s*"
    r"(?P<name>.+)$",
    re.I,
)
_INSIDE = re.compile(
    r"^(?P<name>.+?)\s+(?:in|on|inside|under)\s+(?:my\s+|the\s+)?(?P<where>.+)$", re.I
)


@dataclass(frozen=True)
class Moved:
    """One thing Jarvis did with files: from, to, and the folders it made for it."""

    moves: list[tuple[str, str]] = field(default_factory=list)
    made: list[str] = field(default_factory=list)


class MoveLog:
    """The last moves, in the data folder. Written before anything moves."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def _read(self) -> list[dict[str, Any]]:
        try:
            entries = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return entries if isinstance(entries, list) else []

    def _write(self, entries: list[dict[str, Any]]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(entries[-KEPT_MOVES:], ensure_ascii=False)
        self._path.write_text(text, encoding="utf-8")

    def add(self, done: Moved) -> None:
        self._write([*self._read(), {"moves": done.moves, "made": done.made}])

    def replace_last(self, done: Moved) -> None:
        self.drop_last()
        if done.moves or done.made:
            self.add(done)

    def last(self) -> Moved | None:
        entries = self._read()
        if not entries:
            return None
        entry = entries[-1]
        return Moved([(a, b) for a, b in entry.get("moves", [])], list(entry.get("made", [])))

    def drop_last(self) -> None:
        self._write(self._read()[:-1])


def move_log(ctx: ToolContext) -> MoveLog:
    return MoveLog(ctx.settings.data_dir / "files_moved.json")


# Names and folders


def clean_name(spoken: str) -> str:
    """A name Windows accepts, or a ToolError that says what is wrong with it."""
    text = re.sub(r"\s+dot\s+(\w{2,5})$", r".\1", " ".join(spoken.split()), flags=re.I)
    name = text.strip().strip("\"'").rstrip(". ")
    if not name:
        raise ToolError("Ask the user what the name should be.")
    if _BAD_NAME.search(name) or _RESERVED.match(name) or len(name) > 150:
        raise ToolError(f"Windows does not allow the name '{name}'. Ask for another one.")
    return name


def free_name(target: Path, taken: Iterable[Path] = ()) -> Path:
    """`target`, or the same name with " (2)" when there is something there already."""
    used = {str(path).casefold() for path in taken}
    if not target.exists() and str(target).casefold() not in used:
        return target
    stem, suffix = (target.name, "") if target.is_dir() else (target.stem, target.suffix)
    for number in range(2, 1000):
        other = target.with_name(f"{stem} ({number}){suffix}")
        if not other.exists() and str(other).casefold() not in used:
            return other
    raise ToolError(f"There are too many files called {target.name} in {target.parent.name}.")


def _hidden(path: Path) -> bool:
    try:
        attributes = path.stat(follow_symlinks=False).st_file_attributes
    except (OSError, AttributeError):
        return False
    return bool(attributes & (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM))


def loose_files(folder: Path, guard: FileGuard) -> list[Path]:
    """The files that lie directly in a folder, without what is hidden, secret, or unfinished."""
    try:
        found = sorted(folder.iterdir(), key=lambda path: path.name.casefold())
    except OSError as exc:
        raise ToolError(f"I can't look into {folder.name}: {exc.strerror}.") from exc
    return [
        path
        for path in found
        if path.is_file()
        and not _LEAVE.search(path.name)
        and not guard.is_secret(path)
        and not _hidden(path)
    ]


def _place(guard: FileGuard, spoken: str) -> Path | None:
    """ "Downloads", "my desktop": one of Windows' own folders."""
    name = re.sub(r"^(?:my|the)\s+|\s+(?:folder|directory)$", "", spoken.strip(), flags=re.I)
    folder = {"document": "documents", "download": "downloads"}.get(
        name.casefold(), name.casefold()
    )
    if folder not in _PLACES:
        return None
    for root in guard.roots:
        if root.name.casefold() == folder:
            return root
    try:
        return known_folder(folder).resolve(strict=False)
    except (KeyError, OSError):
        return None


async def folder_for(
    ctx: ToolContext, spoken: str, beside: Path | None = None
) -> tuple[Path, bool]:
    """The folder that is meant, and whether it still has to be made. `beside`: where a new one
    goes when nobody said."""
    guard = ctx.services.files.guard
    text = " ".join(spoken.split()).strip("\"'").rstrip(".")
    if not text:
        raise ToolError("Ask the user which folder.")
    path = Path(text)
    if path.is_absolute():
        resolved = guard.resolve(text)
        return resolved, not await asyncio.to_thread(resolved.is_dir)
    place = _place(guard, text)
    if place is not None:
        return place, False
    named = _NEW_FOLDER.match(text)
    name = named["name"] if named else re.sub(r"^(?:my|the)\s+|\s+folder$", "", text, flags=re.I)
    inside = _INSIDE.match(name)
    if inside and (where := _place(guard, inside["where"])):
        name, beside = inside["name"], where
    parts = [clean_name(part) for part in re.split(r"[\\/]", name) if part.strip()]
    if len(parts) > 1 and (where := _place(guard, parts[0])):
        parts, beside = parts[1:], where
    if beside is not None:
        near = beside.joinpath(*parts)
        if await asyncio.to_thread(near.is_dir):
            return near, False
    if not (named and named["new"]) and len(parts) == 1 and not inside:
        same = [
            hit.path
            for hit in await ctx.services.files.search(parts[0], kind="folder", limit=10)
            if normalize(hit.name) == normalize(parts[0])
        ]
        if len(same) == 1:
            return Path(same[0]), False
        if same:
            options = "; ".join(same[:4])
            raise ToolError(f"There are several folders called {parts[0]}: {options}. Ask which.")
    if beside is None:
        raise ToolError(f"There is no folder called {name}. Ask the user where to make it.")
    return beside.joinpath(*parts), True


def _since(match: re.Match[str], today: date) -> Callable[[date], bool]:
    """Whether a file's day is in the time that was said."""
    when = match["when"].casefold()
    if when == "today":
        return lambda day: day == today
    if when == "yesterday":
        return lambda day: day == today - timedelta(days=1)
    if match["age"]:
        said = match["n"].casefold()
        count = int(said) if said.isdigit() else _NUMBERS[said]
        edge = today - timedelta(days=count * _DAYS[match["span"].casefold()])
        older = match["age"].casefold() == "older"
        return lambda day: day < edge if older else day >= edge
    unit, last = match["unit"].casefold(), match["which"].casefold() == "last"
    if unit == "week":
        start = today - timedelta(days=today.weekday() + (7 if last else 0))
        end = start + timedelta(days=7)
    elif unit == "month":
        start = today.replace(day=1)
        end = (start + timedelta(days=32)).replace(day=1)
        if last:
            start, end = (start - timedelta(days=1)).replace(day=1), start
    else:
        year = today.year - int(last)
        start, end = date(year, 1, 1), date(year + 1, 1, 1)
    return lambda day: start <= day < end


def _is_kind(said: str) -> Callable[[Path], bool]:
    kind = said.casefold().lstrip(".")
    if kind in ("everything", "file", "files"):
        return lambda path: True
    if kind.startswith("screenshot"):
        return lambda path: path.name.casefold().startswith(("screenshot", "screen shot"))
    endings = _SAID.get(kind) or _SAID.get(kind.removesuffix("s")) or (f".{kind}",)
    return lambda path: path.suffix.casefold() in endings


async def _group(ctx: ToolContext, spoken: str) -> list[Path] | None:
    """ "All PDFs in Downloads", "the screenshots on my desktop older than a month". None when it
    is the name of one file."""
    text = " ".join(spoken.split()).rstrip(".")
    when = _WHEN.search(text)
    rest = (text[: when.start()] + text[when.end() :]).strip() if when else text
    match = _GROUP.match(rest)
    if match is not None and not (match["folder"] or when or _MANY.search(rest)):
        return None
    fits = _is_kind(match["kind"]) if match else None
    if match is None:
        match = _NAMED.match(rest)
        if match is None:
            return None
        word = normalize(match["kind"]).removesuffix("s")
        fits = lambda path: word in normalize(path.name)  # noqa: E731
    assert fits is not None
    if match["folder"]:
        folder, missing = await folder_for(ctx, match["folder"])
        if missing:
            raise ToolError(f"There is no folder called {match['folder']}.")
    else:
        selection = await current_selection(ctx.services.files)
        if selection is None or selection.folder is None:
            raise ToolError("Ask the user in which folder.")
        folder = Path(selection.folder)
    _refuse_outside(ctx, folder)
    today = datetime.now().date()
    in_time = _since(when, today) if when else None

    def look() -> list[Path]:
        return [
            path
            for path in loose_files(folder, ctx.services.files.guard)
            if fits(path)
            and (in_time is None or in_time(datetime.fromtimestamp(path.stat().st_mtime).date()))
        ]

    found = await asyncio.to_thread(look)
    if not found:
        raise ToolError(f"There is nothing like that in {folder.name}: {spoken}.")
    return found


def _refuse_outside(ctx: ToolContext, path: Path) -> None:
    check = ctx.services.files.guard.check(str(path))
    if check.risk is Risk.BLOCKED:
        raise ToolError(check.reason or f"{path.name} is not allowed.")


async def files_for(ctx: ToolContext, spoken: list[str]) -> list[Path]:
    """The files and folders that are meant, each once, in the order they were said."""
    found: list[Path] = []
    for text in spoken:
        text = " ".join(str(text).split()).strip("\"'")
        if not text:
            continue
        if not Path(text).is_absolute():
            if _SELECTED.match(text):
                selection = await current_selection(ctx.services.files)
                if selection is None or not selection.paths:
                    raise ToolError("Nothing is selected in File Explorer. Ask which file.")
                found += [Path(path) for path in selection.paths]
                continue
            group = await _group(ctx, text)
            if group is not None:
                found += group
                continue
        found.append(Path(await locate(ctx, text)))
    paths = list(dict.fromkeys(ctx.services.files.guard.resolve(str(path)) for path in found))
    if not paths:
        raise ToolError("Ask the user which files.")
    if len(paths) > MAX_FILES:
        raise ToolError(f"That is {len(paths)} files. I move up to {MAX_FILES} at a time.")
    for path in paths:
        _refuse_outside(ctx, path)
        if any(path == root or path in root.parents for root in ctx.services.files.guard.roots):
            raise ToolError(f"{path.name} is one of your main folders. It stays where it is.")
        if not await asyncio.to_thread(path.exists):
            raise ToolError(f"{path} does not exist.")
    return paths


# Doing it


def _move(source: Path, target: Path) -> None:
    """Blocking. Never onto something that is there: Windows' own rename refuses that."""
    try:
        os.rename(source, target)
    except OSError as exc:
        if getattr(exc, "winerror", None) != OTHER_DRIVE or target.exists():
            raise
        shutil.move(str(source), str(target))


def _why(path: Path, exc: OSError) -> str:
    if getattr(exc, "winerror", None) in IN_USE:
        return f"{path.name} is open in another program"
    if isinstance(exc, FileExistsError):
        return f"there is already a {path.name} there"
    return f"{path.name}: {exc.strerror or exc}"


async def carry_out(
    ctx: ToolContext,
    moves: list[tuple[Path, Path]],
    next_up: Callable[[Path], None] = lambda target: None,
) -> tuple[list[tuple[Path, Path]], list[str]]:
    """Move everything that can be moved. What went, and why the rest did not. `next_up` hears of
    each file before it moves, on another thread."""

    def work() -> tuple[list[tuple[Path, Path]], list[str], list[Path]]:
        made: list[Path] = []
        for folder in dict.fromkeys(target.parent for _, target in moves):
            new = [part for part in (folder, *folder.parents) if not part.exists()]
            folder.mkdir(parents=True, exist_ok=True)
            made += new
        planned = [(str(source), str(target)) for source, target in moves]
        move_log(ctx).add(Moved(planned, [str(folder) for folder in made]))
        done, failed = [], []
        for source, target in moves:
            next_up(target)
            try:
                _move(source, target)
                done.append((source, target))
            except OSError as exc:
                failed.append(_why(source, exc))
        if not done:
            for folder in made:
                with contextlib.suppress(OSError):
                    folder.rmdir()
            made = []
        went = [(str(source), str(target)) for source, target in done]
        move_log(ctx).replace_last(Moved(went, [str(folder) for folder in made]))
        return done, failed, made

    done, failed, made = await asyncio.to_thread(work)
    await asyncio.to_thread(ctx.services.files.moved, done, made)
    return done, failed


def _listed(paths: list[Path]) -> str:
    names = ", ".join(path.name for path in paths[:NAMED])
    return names + (f", and {len(paths) - NAMED} more" if len(paths) > NAMED else "")


def _count(paths: list[Path]) -> str:
    return paths[0].name if len(paths) == 1 else f"{len(paths)} files"


def _result(
    done: list[tuple[Path, Path]], failed: list[str], speech: str, **data: Any
) -> ToolResult:
    if not done:
        return ToolResult.failure(f"Nothing was moved: {'; '.join(failed[:NAMED])}.")
    if failed:
        speech += f" {len(failed)} stayed: {'; '.join(failed[:NAMED])}."
    moved = [{"from": str(source), "to": str(target)} for source, target in done]
    return ToolResult.success(data={"moved": moved, "stayed": failed, **data}, speech=speech)


def _targets(files: list[Path], folder: Path) -> list[tuple[Path, Path]]:
    taken: list[Path] = []
    for path in files:
        taken.append(free_name(folder / path.name, taken))
    return list(zip(files, taken, strict=True))


@tool(risk=Risk.CONFIRM, sensitivity=Sensitivity.PRIVATE, timeout_s=300)
async def move_files(ctx: ToolContext, files: list[str], to: str) -> ToolResult:
    """Move files or folders into another folder, for "move my resume to Documents" or "put all
    the PDFs in Downloads into a folder called Bills". The folder is made when it is not there.
    Asks the user first.

    Args:
        files: What to move, as the user said it: ["my resume"], ["all PDFs in Downloads"],
            ["the screenshots on my desktop"], or ["selected"] for what is selected.
        to: The folder: "Documents", "Bills in Documents", or "a new folder called Bills".
    """
    paths, folder = [Path(path) for path in files], Path(to)
    moves = await asyncio.to_thread(_targets, paths, folder)
    done, failed = await carry_out(ctx, moves)
    speech = f"Moved {_count([target for _, target in done])} to {folder.name}." if done else ""
    return _result(done, failed, speech, folder=str(folder))


@move_files.preparer
async def _prepare_move(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    paths = await files_for(ctx, args["files"])
    parents = Counter(path.parent for path in paths)
    source = parents.most_common(1)[0][0]
    folder, new = await folder_for(ctx, args["to"], beside=source)
    _refuse_outside(ctx, folder)
    if any(folder == path or path in folder.parents for path in paths):
        raise ToolError("A folder can't be moved into itself.")
    going = [path for path in paths if path.parent != folder]
    if not going:
        raise ToolError(f"{_count(paths)} is already in {folder.name}.")
    renamed = [t for s, t in await asyncio.to_thread(_targets, going, folder) if s.name != t.name]
    origin = f" from {source.name}" if len(parents) == 1 else ""
    where = f"a new folder {folder.name} in {folder.parent.name}" if new else folder.name
    names = f": {_listed(going)}" if len(going) > 1 else ""
    taken = f". {_count(renamed)} gets a new name, because it is taken there" if renamed else ""
    return Prepared(
        args={"files": [str(path) for path in going], "to": str(folder)},
        summary=f"Move {_count(going)}{origin} to {where}{names}{taken}",
        risk=Risk.CONFIRM,
        reason=REASON,
    )


@tool(risk=Risk.CONFIRM, sensitivity=Sensitivity.PRIVATE, timeout_s=60)
async def rename_file(ctx: ToolContext, file: str, name: str) -> ToolResult:
    """Give a file or folder another name, for "rename my resume to Resume 2027". The kind of
    file stays the same. Asks the user first.

    Args:
        file: The file's name now, as the user said it, a full path, or "selected".
        name: The new name, without the folder.
    """
    source = Path(file)
    done, failed = await carry_out(ctx, [(source, source.with_name(name))])
    return _result(done, failed, f"It is called {name} now.")


def new_name(path: Path, spoken: str) -> str:
    """The new name with the file's own ending, also when only the name was said."""
    name = clean_name(spoken)
    if path.is_dir() or not path.suffix:
        return name
    ending = Path(name).suffix
    if ending.casefold() == path.suffix.casefold():
        return name
    if ending and mimetypes.guess_type(name)[0]:
        raise ToolError(
            f"{path.name} is a {path.suffix} file. A new name does not turn it into {ending}."
        )
    return name + path.suffix


@rename_file.preparer
async def _prepare_rename(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    paths = await files_for(ctx, [args["file"]])
    if len(paths) > 1:
        raise ToolError(f"That is {len(paths)} files. Ask the user which one to rename.")
    path = paths[0]
    name = await asyncio.to_thread(new_name, path, args["name"])
    target = path.with_name(name)
    _refuse_outside(ctx, target)
    if name == path.name:
        raise ToolError(f"It is already called {name}.")
    if name.casefold() != path.name.casefold() and await asyncio.to_thread(target.exists):
        raise ToolError(f"There is already a {name} in {path.parent.name}. Ask for another name.")
    return Prepared(
        args={"file": str(path), "name": name},
        summary=f"Rename {path.name} in {path.parent.name} to {name}",
        risk=Risk.CONFIRM,
        reason="it changes the name of a file of yours",
    )


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE, timeout_s=30)
async def make_folder(ctx: ToolContext, name: str, where: str = "") -> ToolResult:
    """Make a new, empty folder, for "make a folder called Trips on my desktop".

    Args:
        name: What the folder is called.
        where: The folder it goes in, for example "Desktop" or "Documents". Leave it out when
            the user did not say: then it is the folder open in File Explorer, or the desktop.
    """
    folder = Path(where) / name

    def make() -> None:
        folder.mkdir()
        move_log(ctx).add(Moved(made=[str(folder)]))

    try:
        await asyncio.to_thread(make)
    except FileExistsError:
        return ToolResult.failure(f"There is already a {name} in {folder.parent.name}.")
    except OSError as exc:
        return ToolResult.failure(f"Windows did not make the folder: {exc.strerror}.")
    await asyncio.to_thread(ctx.services.files.moved, [], [folder])
    speech = f"Made the folder {name} in {folder.parent.name}."
    return ToolResult.success(data={"path": str(folder)}, speech=speech)


@make_folder.preparer
async def _prepare_make(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    guard = ctx.services.files.guard
    said = (args.get("where") or "").strip()
    if said:
        parent, missing = await folder_for(ctx, said)
        if missing:
            raise ToolError(f"There is no folder called {said}. Ask the user where it should go.")
    else:
        selection = await current_selection(ctx.services.files)
        here = Path(selection.folder) if selection is not None and selection.folder else None
        allowed = here is not None and guard.inside(here.resolve(strict=False))
        parent = here if here is not None and allowed else (_place(guard, "desktop") or Path())
    check = guard.check(str(parent / clean_name(args["name"])))
    return Prepared(
        args={"name": check.path.name, "where": str(check.path.parent)},
        summary=f"Make the folder {check.path.name} in {check.path.parent.name}",
        risk=check.risk,
        reason=check.reason,
    )


def _sorted_into(path: Path, by: str) -> str:
    if by == "month":
        return datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m")
    ending = path.suffix.casefold()
    return next((kind for kind, endings in KINDS.items() if ending in endings), "Other")


@tool(risk=Risk.CONFIRM, sensitivity=Sensitivity.PRIVATE, timeout_s=300)
async def sort_files(
    ctx: ToolContext, folder: str, by: Literal["kind", "month"] = "kind"
) -> ToolResult:
    """Tidy up a folder: the files that lie loose in it go into folders inside it, by kind
    (Pictures, Documents, Videos) or by month. Folders and shortcuts stay. Asks the user first.

    Args:
        folder: The folder to tidy up, for example "Downloads" or "Desktop".
        by: "kind" or "month".
    """
    root = Path(folder)

    def plan() -> list[tuple[Path, Path]]:
        files = loose_files(root, ctx.services.files.guard)[:MAX_FILES]
        taken: list[Path] = []
        for path in files:
            taken.append(free_name(root / _sorted_into(path, by) / path.name, taken))
        return list(zip(files, taken, strict=True))

    moves = sorted(await asyncio.to_thread(plan), key=lambda move: move[1].parent)
    into = Counter(target.parent.name for _, target in moves)
    names, loop = list(into), asyncio.get_running_loop()
    steps = [f"{into[name]} into {name}" for name in names]
    told = -1

    def next_up(target: Path) -> None:
        nonlocal told
        at = names.index(target.parent.name)
        if at != told:
            told = at
            asyncio.run_coroutine_threadsafe(tell(ctx, steps, at), loop)

    done, failed = await carry_out(ctx, moves, next_up)
    await tell(ctx, [] if failed else steps, len(steps))
    groups = Counter(target.parent.name for _, target in done)
    said = ", ".join(f"{count} in {name}" for name, count in groups.most_common(5))
    files = "1 file" if len(done) == 1 else f"{len(done)} files"
    return _result(done, failed, f"Sorted {files} in {root.name}: {said}.", folder=str(root))


@sort_files.preparer
async def _prepare_sort(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    folder, missing = await folder_for(ctx, args["folder"])
    if missing:
        raise ToolError(f"There is no folder called {args['folder']}.")
    _refuse_outside(ctx, folder)
    by = args.get("by") or "kind"
    files = await asyncio.to_thread(loose_files, folder, ctx.services.files.guard)
    if not files:
        raise ToolError(f"No files lie loose in {folder.name}, so there is nothing to sort.")
    groups = Counter(_sorted_into(path, by) for path in files[:MAX_FILES])
    into = ", ".join(f"{name} ({count})" for name, count in groups.most_common(6))
    more = f" (the first {MAX_FILES} of {len(files)})" if len(files) > MAX_FILES else ""
    return Prepared(
        args={"folder": str(folder), "by": by},
        summary=f"Sort {min(len(files), MAX_FILES)} files in {folder.name}{more} into {into}",
        risk=Risk.CONFIRM,
        reason=REASON,
    )


@tool(risk=Risk.CONFIRM, sensitivity=Sensitivity.PRIVATE, timeout_s=300)
async def undo_files(ctx: ToolContext) -> ToolResult:
    """Put the files back that Jarvis moved, renamed, or sorted last, for "put the files back"."""
    last = await asyncio.to_thread(move_log(ctx).last)
    if last is None:
        return ToolResult.failure("There is nothing to put back.")

    def work() -> tuple[list[tuple[Path, Path]], list[str], int]:
        done, failed = [], []
        for source, target in reversed(_still_there(last)):
            try:
                source.parent.mkdir(parents=True, exist_ok=True)
                same = str(source).casefold() == str(target).casefold()  # "a.txt" to "A.txt"
                back = source if same else free_name(source)
                _move(target, back)
                done.append((target, back))
            except OSError as exc:
                failed.append(_why(target, exc))
        gone = 0
        for folder in sorted(last.made, key=len, reverse=True):
            try:
                Path(folder).rmdir()  # only when it is empty
                gone += 1
            except OSError:
                continue
        if not failed:
            move_log(ctx).drop_last()
        return done, failed, gone

    done, failed, gone = await asyncio.to_thread(work)
    await asyncio.to_thread(ctx.services.files.moved, done, [])
    if not done and not failed:
        made = "The folder is gone again." if gone else "There was nothing left to put back."
        return ToolResult.success(data={"moved": []}, speech=made)
    what = done[0][1].name if len(done) == 1 else f"{len(done)} files"
    return _result(done, failed, f"Put {what} back.")


def _still_there(last: Moved) -> list[tuple[Path, Path]]:
    """What can go back: it is where Jarvis put it."""
    return [(Path(a), Path(b)) for a, b in last.moves if Path(b).exists()]


@undo_files.preparer
async def _prepare_undo(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    last = await asyncio.to_thread(move_log(ctx).last)
    if last is None:
        raise ToolError("There is nothing to put back: no files were moved.")
    there = await asyncio.to_thread(_still_there, last)
    for source, _ in there:
        _refuse_outside(ctx, source)
    if there:
        froms = Counter(source.parent.name for source, _ in there)
        names = [source for source, _ in there]
        summary = f"Put {_count(names)} back in {froms.most_common(1)[0][0]}"
        summary += f": {_listed(names)}" if len(names) > 1 else ""
    elif last.made:
        summary = f"Take away the empty folder {Path(last.made[0]).name}"
    else:
        raise ToolError("Those files are not where I put them any more.")
    return Prepared(args={}, summary=summary, risk=Risk.CONFIRM, reason=REASON)
