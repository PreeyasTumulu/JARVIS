"""Jarvis starts Ollama when the PC did not (ADR-205). Nothing is started here."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from rich.console import Console

from jarvis.first_start import Ollama
from jarvis.server.serve import _check_model
from tests.conftest import MakeApp

WARNING = "Can't reach http://127.0.0.1:11434/v1. Start Ollama, then try again."


class Fake(Ollama):
    def __init__(self, folder: Path, runs: bool = False) -> None:
        super().__init__("http://127.0.0.1:11434", folder)
        self.runs, self.started = runs, 0

    def start(self) -> None:
        self.started += 1
        self.runs = True

    async def names(self, http: Any) -> set[str] | None:
        return {"jarvis-hermes3"} if self.runs else None


@pytest.mark.parametrize(
    ("installed", "runs", "url", "starts"),
    [
        (True, False, "http://127.0.0.1:11434/v1", 1),
        (False, False, "http://127.0.0.1:11434/v1", 0),
        (True, True, "http://127.0.0.1:11434/v1", 0),  # it runs: the model is missing
        (True, False, "http://192.168.1.9:11434/v1", 0),  # another PC's
    ],
)
async def test_ollama_is_started_when_it_is_here_and_does_not_run(
    make_app: MakeApp,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    installed: bool,
    runs: bool,
    url: str,
    starts: int,
) -> None:
    app = make_app().app
    ollama = Fake(tmp_path, runs)
    if installed:
        ollama.app.touch()
    app.settings.llm.active().base_url = url
    warmed: list[str] = []

    async def check() -> str | None:
        return None if ollama.started else WARNING

    monkeypatch.setattr(app.llm, "check", check)
    monkeypatch.setattr(app.agent, "warm_up_in_background", lambda: warmed.append("model"))
    console = Console(record=True, width=200)
    await _check_model(app, console, ollama)
    assert ollama.started == starts
    assert warmed == ["model"] * starts
    assert ("Start Ollama" in console.export_text()) is not bool(starts)
