"""Open web pages in your browser. Only http and https links are allowed."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

from jarvis.tools.apps import front
from jarvis.tools.base import Prepared, Risk, Sensitivity, ToolContext, ToolResult
from jarvis.tools.registry import tool
from jarvis.tools.web.tabs import browser_exe, chosen_browser, open_page

_LOOKS_LIKE_DOMAIN = re.compile(r"^[\w.-]+\.[a-z]{2,}(/.*)?$", re.IGNORECASE)


def normalize_url(text: str) -> str:
    url = text.strip()
    if "://" not in url and _LOOKS_LIKE_DOMAIN.match(url):
        url = f"https://{url}"
    return url


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PUBLIC, timeout_s=15, egress=True)
async def open_url(ctx: ToolContext, url: str, browser: str = "") -> ToolResult:
    """Open a web page in a new tab of the user's browser.

    Args:
        url: The address, for example "github.com" or "https://python.org/downloads".
        browser: The browser if the user named one, for example "brave". Leave out otherwise.
    """
    shown = await open_page(url, await browser_exe(ctx, browser))
    host = urlparse(url).hostname or url
    return ToolResult.success(
        data={"opened": url, "in_front": bool(shown)},
        speech=f"Opening {host}.{front.said(shown)}",
    )


@open_url.preparer
async def _prepare_open_url(ctx: ToolContext, args: dict[str, Any]) -> Prepared:
    url = normalize_url(args["url"])
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return Prepared(
            args={"url": url},
            summary=f"Open {url}",
            risk=Risk.BLOCKED,
            reason="only http and https web addresses can be opened",
        )
    name, _exe, risk, reason = await chosen_browser(ctx, str(args.get("browser") or ""))
    return Prepared(
        args={"url": url, **({"browser": name} if name else {})},
        summary=f"Open {url} in {name or 'the browser'}",
        risk=risk,
        reason=reason,
    )
