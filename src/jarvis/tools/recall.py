"""Recall: memories and past commands found by meaning (ADR-065).

"What did I ask about Docker last week" searches the local command history (what you said and
what Jarvis answered) by meaning, within a time range. Memories relevant to a request are
found the same way and repeated next to it for the model, so hundreds of memories work, not
only the newest few. Without the embedding model both fall back to shared words.

The results are private, and untrusted: an old answer may quote a web page or a message.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta
from typing import Any

from jarvis.core.meaning import MeaningUnavailable
from jarvis.core.prompts import related_memories
from jarvis.services import Services
from jarvis.tools.base import (
    FINAL,
    Prepared,
    Risk,
    Sensitivity,
    ToolContext,
    ToolError,
    ToolResult,
)
from jarvis.tools.registry import tool

log = logging.getLogger(__name__)

MEMORY_MATCH = 0.51  # measured: unrelated requests scored up to 0.49, real matches 0.52 to 0.77
MEMORY_MARGIN = 0.06
HISTORY_MATCH = 0.5
ANSWER_CHARS = 200
EVER = ("", "ever", "all", "any time", "anytime", "all time")
EVERYTHING = {"everything", "all", "all of it", "my history", "history", "all my history"}
FILLER = {"i", "the", "a", "an", "about", "what", "did", "my", "me", "that", "of", "asked", "said"}
FORGET_HISTORY = "forget_history"  # the agent also clears the conversation after this one
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


async def relevant_memories(services: Services, request: str, limit: int = 3) -> list[str]:
    """Memories that fit the request, by meaning when possible, else by shared words.

    Only searches: vectors are written after a turn (`after_turn`), never on the reply path.
    """
    memories = services.memory.all()
    if not memories:
        return []
    index = services.meaning
    if index is not None:
        try:
            found = await index.search("memory", request, limit=limit + 2)
        except MeaningUnavailable as exc:
            log.info("Memory search by meaning unavailable (%s); using words", exc)
        else:
            texts = {m.id: m.text for m in memories}
            found = [(i, score) for i, score in found if i in texts][:limit]  # not yet pruned
            if found:
                best = found[0][1]
                return [
                    texts[i]
                    for i, score in found
                    if score >= MEMORY_MATCH and best - score <= MEMORY_MARGIN
                ]
    return related_memories(request, [m.text for m in memories])[:limit]


async def after_turn(services: Services, history_rows: int = 50) -> None:
    """Bring the vectors up to date once the answer is out (ADR-084): new and forgotten
    memories, and the latest commands, so recall finds them without waiting."""
    index = services.meaning
    if index is None:
        return
    try:
        await index.sync("memory", [(m.id, m.text) for m in services.memory.all()])
        history = services.history
        if history is not None:
            await index.prune("history", history.ids())
            rows = history.recent(history_rows)
            await index.add("history", [(row["id"], row["input_text"]) for row in rows])
    except MeaningUnavailable as exc:
        log.info("Vectors not updated after the turn (%s)", exc)
    except Exception:
        log.exception("Vectors not updated after the turn")


def past_range(when: str, now: datetime) -> tuple[datetime, datetime, str]:
    """(start, end, label) for today, yesterday, this week, last week, this month, last
    month, a weekday (the last one), a date, "N days ago", or anything else as all time."""
    words = " ".join(when.casefold().split()).removeprefix("on ").removeprefix("last ")
    raw = " ".join(when.casefold().split())
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if raw in EVER:
        return datetime.min.replace(tzinfo=now.tzinfo), now, "ever"
    if raw == "today":
        return midnight, now, "today"
    if raw == "yesterday":
        return midnight - timedelta(days=1), midnight, "yesterday"
    week_start = midnight - timedelta(days=midnight.weekday())
    if raw == "this week":
        return week_start, now, "this week"
    if raw in ("last week", "past week"):
        return week_start - timedelta(days=7), week_start, "last week"
    month_start = midnight.replace(day=1)
    if raw == "this month":
        return month_start, now, "this month"
    if raw in ("last month", "past month"):
        previous = (month_start - timedelta(days=1)).replace(day=1)
        return previous, month_start, "last month"
    if words in WEEKDAYS:
        back = (midnight.weekday() - WEEKDAYS.index(words)) % 7 or 7
        start = midnight - timedelta(days=back)
        return start, start + timedelta(days=1), f"on {words.capitalize()}"
    parts = raw.split()
    if len(parts) == 3 and parts[1] in ("days", "day") and parts[2] == "ago" and parts[0].isdigit():
        start = midnight - timedelta(days=int(parts[0]))
        return start, start + timedelta(days=1), raw
    try:
        day = datetime.fromisoformat(raw).replace(tzinfo=now.tzinfo)
    except ValueError:
        return datetime.min.replace(tzinfo=now.tzinfo), now, "ever"
    start = day.replace(hour=0, minute=0, second=0, microsecond=0)
    return start, start + timedelta(days=1), f"on {start.strftime('%A %d %B')}"


def _spoken_when(moment: datetime, now: datetime) -> str:
    local = moment.astimezone()
    clock = local.strftime("%I:%M %p").lstrip("0")
    if local.date() == now.date():
        return f"today at {clock}"
    if local.date() == (now - timedelta(days=1)).date():
        return f"yesterday at {clock}"
    if (now - local).days < 7:
        return f"{local.strftime('%A')} at {clock}"
    return local.strftime("%d %B")


def _words_match(query: str, text: str) -> bool:
    asked = set(query.casefold().split()) - {"i", "the", "a", "about", "what", "did", "my", "me"}
    return bool(asked & set(text.casefold().split()))


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE, untrusted=True, timeout_s=60)
async def recall(ctx: ToolContext, about: str, when: str | None = None) -> ToolResult:
    """Look back at what the user asked Jarvis before and what Jarvis answered, for "what did I
    ask about Docker last week", "when did I message Ravi", or "what was that song I asked
    about yesterday".

    Args:
        about: What the earlier request was about, in a few words, for example "docker".
        when: today, yesterday, this week, last week, this month, last month, a weekday, a
            date as YYYY-MM-DD, or leave it out for any time.
    """
    now = datetime.now().astimezone()
    start, end, label = past_range(when or "", now)
    history = ctx.services.history
    rows = history.between(start, end, exclude_turn=ctx.turn_id) if history else []
    if not rows:
        return ToolResult.success(data={"found": []}, speech=f"I have no commands from {label}.")
    found: list[dict[str, Any]] = []
    index = ctx.services.meaning
    by_id = {row["id"]: row for row in rows}
    picked: list[int] = []
    if index is not None:
        try:
            await index.add("history", [(row["id"], row["input_text"]) for row in rows])
            hits = await index.search("history", about, among=list(by_id), limit=5)
            picked = [i for i, score in hits if score >= HISTORY_MATCH]
        except MeaningUnavailable as exc:
            log.info("History search by meaning unavailable (%s); using words", exc)
            index = None
    if index is None:
        picked = [row["id"] for row in rows if _words_match(about, row["input_text"])][-5:][::-1]
    for item_id in picked:
        row = by_id[item_id]
        answer = " ".join(str(row["response_text"] or "").split())
        if len(answer) > ANSWER_CHARS:
            answer = answer[: ANSWER_CHARS - 3] + "..."
        found.append(
            {
                "when": _spoken_when(datetime.fromisoformat(row["ts"]), now),
                "you_said": row["input_text"],
                "jarvis_answered": answer,
            }
        )
    if not found:
        raise ToolError(f"I found nothing about {about} from {label}.")
    first = found[0]
    speech = f'{first["when"].capitalize()} you asked "{first["you_said"]}".'
    if len(found) > 1:
        speech += f" And {len(found) - 1} more like it."
    return ToolResult.success(data={"range": label, "found": found}, speech=speech)


@tool(risk=Risk.CONFIRM, sensitivity=Sensitivity.PRIVATE, timeout_s=30)
async def forget_history(ctx: ToolContext, about: str = "", when: str | None = None) -> ToolResult:
    """Delete past commands and Jarvis's answers from its history, for "forget what I asked about
    my doctor", "delete yesterday's commands", or "clear my history". For a fact the user asked
    you to remember, use forget instead.

    Args:
        about: Words from the commands to delete, for example "doctor", or "everything".
        when: today, yesterday, this week, last week, this month, last month, a weekday, a
            date as YYYY-MM-DD, or leave it out for any time.
    """
    match = re.fullmatch(r"id:([\d,]+)", about)
    history = ctx.services.history
    if match is None or history is None:
        raise ToolError("Nothing was confirmed to delete.")
    ids = [int(i) for i in match.group(1).split(",")]
    history.forget(ids)
    noun = "that command" if len(ids) == 1 else f"those {len(ids)} commands"
    return ToolResult.success(data={"deleted": len(ids)}, speech=f"Okay, I've deleted {noun}.")


@forget_history.preparer
async def _prepare_forget_history(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    """Words, not meaning: what gets deleted should be easy to predict, and the question that
    asks first says how many and shows one."""
    about = " ".join(str(args.get("about") or "").casefold().split())
    when = str(args.get("when") or "")
    if not about and not when.strip():
        raise ToolError("Ask the user what to delete: which words, or from when.")
    now = datetime.now().astimezone()
    start, end, label = past_range(when, now)
    if label == "ever" and " ".join(when.casefold().split()) not in EVER:
        raise ToolError(f"I don't understand the time '{when}'. Try yesterday or last week.")
    history = ctx.services.history
    rows = history.between(start, end, include_stopped=True) if history else []
    wanted = set(re.findall(r"\w+", about)) - FILLER
    if about not in EVERYTHING and about:
        if not wanted:
            raise ToolError("Ask the user which words to look for.")
        rows = [row for row in rows if wanted <= _words_of(row)]
    if not rows:
        raise ToolError("I found no past commands like that.")
    latest = rows[-1]["input_text"]
    noun = "1 past command" if len(rows) == 1 else f"{len(rows)} past commands"
    return Prepared(
        args={"about": "id:" + ",".join(str(row["id"]) for row in rows), "when": None},
        summary=f'Delete {noun} ({label}), such as "{latest}"',
        risk=Risk.CONFIRM,
        reason="deleting them cannot be undone",
        final=FINAL,
    )


def _words_of(row: dict[str, Any]) -> set[str]:
    return set(re.findall(r"\w+", f"{row['input_text']} {row['response_text'] or ''}".casefold()))
