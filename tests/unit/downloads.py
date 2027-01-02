"""Downloads of models that stay on this PC."""

from __future__ import annotations

import contextlib
from typing import Any

import httpx
import pytest

from jarvis.voice import models


def serves(monkeypatch: pytest.MonkeyPatch, data: dict[str, bytes]) -> list[str]:
    """What `models` downloads comes from here, by file name. The addresses that were asked for."""
    asked: list[str] = []

    def stream(method: str, url: str, **_: Any) -> Any:
        asked.append(url)
        body = data[url.rpartition("/")[2]]
        answer = httpx.Response(200, content=body, request=httpx.Request(method, url))
        return contextlib.nullcontext(answer)

    monkeypatch.setattr(models.httpx, "stream", stream)
    return asked
