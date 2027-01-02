"""Empty the recycle bin. It cannot be taken back, so it always asks and says what goes."""

from __future__ import annotations

import asyncio
from typing import Any

from jarvis.platform import recycle_bin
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


def _size(count: int) -> str:
    for unit, size in (("GB", 1e9), ("MB", 1e6)):
        if count >= size:
            return f"{round(count / size, 1):g} {unit}"
    return "less than a megabyte"


@tool(risk=Risk.CONFIRM, sensitivity=Sensitivity.PRIVATE, timeout_s=120)
async def empty_recycle_bin(ctx: ToolContext) -> ToolResult:
    """Empty the Windows recycle bin, which deletes what is in it for good."""
    try:
        count, size = await asyncio.to_thread(recycle_bin.holds)
        if not count:
            return ToolResult.success(speech="The recycle bin is empty already.")
        await asyncio.to_thread(recycle_bin.empty)
    except OSError as exc:
        raise ToolError(f"{exc}.") from exc
    return ToolResult.success(
        data={"items": count, "bytes": size}, speech=f"Done. That freed {_size(size)}."
    )


@empty_recycle_bin.preparer
async def _prepare_empty(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    try:
        count, size = await asyncio.to_thread(recycle_bin.holds)
    except OSError as exc:
        raise ToolError(f"{exc}.") from exc
    if not count:
        raise ToolError("The recycle bin is empty already.")
    things = "one file or folder" if count == 1 else f"{count:,} files and folders"
    return Prepared(
        args=args,
        summary=f"Empty the recycle bin: {things}, {_size(size)}",
        risk=Risk.CONFIRM,
        reason="they are deleted for good",
        final=FINAL,
    )
