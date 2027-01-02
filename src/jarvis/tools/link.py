"""Your phone, linked to this PC (ADR-184): show the code, say which ones are linked, end it."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from jarvis.tools.base import Prepared, Risk, Sensitivity, ToolContext, ToolError, ToolResult
from jarvis.tools.registry import tool

if TYPE_CHECKING:
    from jarvis.link.keys import Phone
    from jarvis.link.service import PhoneLink


def _link(ctx: ToolContext) -> PhoneLink:
    link = ctx.services.link
    if link is None:
        raise ToolError("That works while Jarvis runs with its window (jarvis serve).")
    return link


@tool(risk=Risk.CONFIRM, sensitivity=Sensitivity.PRIVATE, timeout_s=30)
async def link_phone(ctx: ToolContext) -> ToolResult:
    """Show a QR code that links your phone to this PC, for "link my phone" and "pair my phone".
    The phone can then ask this PC's model, and about what Jarvis remembers."""
    from jarvis.link.service import LinkError

    try:
        await _link(ctx).show()
    except LinkError as exc:
        raise ToolError(str(exc)) from exc
    return ToolResult.success(
        speech="Scan the code with the Jarvis app on your phone. It is good for five minutes."
    )


@link_phone.preparer
async def _prepare_link_phone(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    _link(ctx)
    return Prepared(args=args, summary="Show a code that lets a phone use this PC's Jarvis")


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PRIVATE)
async def linked_phones(ctx: ToolContext) -> ToolResult:
    """Say which phones are linked to this PC."""
    names = [one.name for one in _link(ctx).phones.all()]
    said = f"Linked: {_listed(names)}." if names else 'No phone is linked. Say "link my phone".'
    return ToolResult.success(data=names, speech=said)


@tool(risk=Risk.CONFIRM, sensitivity=Sensitivity.PRIVATE)
async def unlink_phone(ctx: ToolContext, name: str = "") -> ToolResult:
    """End the link with a phone, for "unlink my phone". It can no longer ask this PC anything.

    Args:
        name: Which phone. Empty when there is only one.
    """
    phone = _which(ctx, name)
    await _link(ctx).remove(phone.id)
    return ToolResult.success(speech=f"{phone.name} is no longer linked.")


@unlink_phone.preparer
async def _prepare_unlink_phone(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    phone = _which(ctx, str(args.get("name") or ""))
    return Prepared(args={"name": phone.name}, summary=f"End the link with {phone.name}")


def _which(ctx: ToolContext, name: str) -> Phone:
    phones = _link(ctx).phones.all()
    if not phones:
        raise ToolError("No phone is linked.")
    wanted = name.casefold().strip()
    fits = [one for one in phones if wanted in one.name.casefold()]
    if len(fits) != 1:
        raise ToolError(f"Which one: {_listed([one.name for one in phones])}?")
    return fits[0]


def _listed(names: list[str]) -> str:
    return " and ".join(filter(None, [", ".join(names[:-1]), *names[-1:]]))
