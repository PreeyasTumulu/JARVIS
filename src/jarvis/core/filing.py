"""Requests about files that have one meaning: move, rename, make a folder, tidy up (ADR-157).

"Move Milk to Done" and "put Notepad on the left" are about windows, so a sentence counts here
only when it names one of your folders, or says "folder" or "file". The tools find the files and
ask before anything moves; everything else goes to the model.
"""

from __future__ import annotations

import re
from typing import Any

Call = tuple[str, dict[str, Any]]

_PLACE = r"(?:my\s+|the\s+)?(?:documents|desktop|downloads|pictures|videos|music)(?:\s+folder)?"
# A folder's name, up to the next "to": in "the photos on my desktop to the Trips folder" the
# folder is Trips.
_NAME = r"(?:(?!\b(?:to|into)\b)[\w&'. -])+?"
_FOLDER = (
    rf"{_PLACE}|(?:(?:a|another|the|my)\s+)?(?:new\s+)?folder\s+(?:called\s+|named\s+)?\S.*|"
    rf"(?:my\s+|the\s+)?{_NAME}\s+folder(?:\s+(?:in|on|inside)\s+{_PLACE})?|"
    rf"{_NAME}\s+(?:in|on|inside)\s+{_PLACE}"
)
_MOVE = re.compile(
    rf"^(?:move|put|shift|transfer)\s+(?P<what>.+?)\s+(?:over\s+)?"
    rf"(?:to|into|in|onto|on|inside)\s+(?P<to>{_FOLDER})$",
    re.I,
)
_FILES = re.compile(
    r"\b(?:files?|folders?|pdfs?|documents?|pictures|photos|images|screenshots?|videos|songs|"
    r"spreadsheets?|presentations?|installers?|zips?|selected|resume|cv|invoices?|report|"
    r"everything (?:in|on))\b|\.\w{2,4}\b",
    re.I,
)
_RENAME = re.compile(r"^rename\s+(?P<what>.+?)\s+(?:to|as|into)\s+(?P<name>.+)$", re.I)
_NO_FILE = re.compile(
    r"\b(?:tab|tabs|sheet|chat|group|column|playlist|project|session|layer|slide|window|app|"
    r"variable|function|branch|contact|meeting|event|mouse|cursor|volume|note)\b",
    re.I,
)
_MAKE = re.compile(
    rf"^(?:make|create|add)\s+(?:me\s+)?(?:a\s+)?(?:new\s+)?(?:empty\s+)?folder"
    rf"(?:\s+(?:in|on|inside)\s+(?P<first>{_PLACE}))?\s+(?:called|named)\s+(?P<name>.+?)"
    rf"(?:\s+(?:in|on|inside)\s+(?P<where>{_PLACE}|(?:my\s+|the\s+)?[\w&'-]+\s+folder))?$",
    re.I,
)
_SORT = re.compile(
    rf"^(?:sort|sort out|tidy|tidy up|organi[sz]e|clean up|group)\s+"
    rf"(?:(?:all\s+)?(?:the\s+|my\s+)?files\s+(?:in|on)\s+)?"
    rf"(?P<folder>{_PLACE}|(?:my\s+|the\s+)?[\w&'-]+\s+folder)(?:\s+up)?"
    rf"(?:\s+(?:by|into)\s+(?:file\s+)?(?P<by>type|types|kind|kinds|month|months|date))?$",
    re.I,
)
_BACK = re.compile(
    r"^(?:(?:put|move)\s+(?:all\s+)?(?:the|those|these|my)\s+(?:files?|folders?|documents?|"
    r"pdfs|pictures|photos)\s+back(?:\s+(?:where|to where)\s+(?:they|it)\s+(?:were|was))?|"
    r"undo\s+(?:the\s+)?(?:last\s+)?(?:file\s+)?(?:move|rename|sorting))$",
    re.I,
)
IT = re.compile(r"^(?:it|that|this|that file|this file|the file|them|those)$", re.I)


def filing_call(text: str) -> Call | None:
    """The tool and its arguments for a request about files, or None."""
    said = " ".join(text.split()).rstrip(".!? ")
    if _BACK.match(said):
        return "undo_files", {}
    made = _MAKE.match(said)
    if made:
        where = made["where"] or made["first"]
        return "make_folder", {"name": made["name"], **({"where": where} if where else {})}
    tidied = _SORT.match(said)
    if tidied:
        by = "month" if (tidied["by"] or "").casefold().startswith(("month", "date")) else "kind"
        return "sort_files", {"folder": tidied["folder"], "by": by}
    renamed = _RENAME.match(said)
    if renamed and not _NO_FILE.search(renamed["what"]):
        return "rename_file", {"file": renamed["what"], "name": renamed["name"]}
    moved = _MOVE.match(said)
    if moved and not _NO_FILE.search(moved["what"]):
        what, to = moved["what"], moved["to"]
        says_folder = re.search(r"\bfolder\b", to, re.I) is not None
        if says_folder or _FILES.search(what) or IT.match(what) or said.casefold()[:4] == "move":
            return "move_files", {"files": [what], "to": to}
    return None
