"""Jarvis's own models at Ollama (ADR-197): the files in config/ollama are what is made from them,
and a model with the faulty template is mended, once."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from jarvis.config import ProviderSettings
from jarvis.first_start import MODELS
from jarvis.llm import model_file
from jarvis.llm.client import LLMClient
from jarvis.llm.model_file import EITHER, FILES, FOLDER, mend, recipe

ROOT = "http://127.0.0.1:11434"
# The part that counts of the template that hermes3 brings along
FAULTY = """{{- if .Tools }}<|im_start|>system
tools{{ .Tools }}<|im_end|>
{{- else if .System }}<|im_start|>system
{{ .System }}<|im_end|>
{{ end }}"""


class Ollama:
    """Answers what Ollama would, and keeps what it was asked."""

    def __init__(self, template: str | None = None, *, works: bool = True) -> None:
        self.template, self.works = template, works
        self.asked: list[tuple[str, dict[str, Any]]] = []

    def post(self, url: str, *, json: dict[str, Any], timeout: float) -> httpx.Response:
        call = url.removeprefix(f"{ROOT}/api/")
        self.asked.append((call, json))
        request = httpx.Request("POST", url)
        if call == "show" and self.template is None:
            return httpx.Response(404, json={"error": "not found"}, request=request)
        if call == "show":
            return httpx.Response(200, json={"template": self.template}, request=request)
        if call == "create" and not self.works:
            return httpx.Response(500, json={"error": "no"}, request=request)
        if call == "create":
            self.template = json["template"]
        return httpx.Response(200, json={"status": "success"}, request=request)

    @property
    def calls(self) -> list[str]:
        return [call for call, _ in self.asked]


@pytest.fixture
def ollama(monkeypatch: pytest.MonkeyPatch) -> Callable[..., Ollama]:
    def made(template: str | None = None, **more: Any) -> Ollama:
        server = Ollama(template, **more)
        monkeypatch.setattr(httpx, "post", server.post)
        return server

    return made


def test_every_model_of_jarvis_has_its_file() -> None:
    for alias, name in FILES.items():
        made = recipe(alias)
        assert made is not None
        assert made["model"] == alias
        assert made["parameters"] == {"num_ctx": 8192, "temperature": 0.2}
        assert f"ollama create {alias} -f config/ollama/{name}.Modelfile" in (
            FOLDER / f"{name}.Modelfile"
        ).read_text(encoding="utf-8")
    for model in MODELS.values():
        if model.alias:
            made = recipe(model.alias)
            assert made is not None
            assert made["from"] == model.source


def test_a_model_of_yours_has_none() -> None:
    assert recipe("gemma4:e4b") is None
    assert recipe("hermes3:8b") is None


@pytest.mark.parametrize("alias", ["jarvis-hermes3", "jarvis-hermes3-3b", "jarvis-hermes3:latest"])
def test_hermes_reads_the_rules_and_the_tools(alias: str) -> None:
    made = recipe(alias)
    assert made is not None
    template = made["template"]
    assert not EITHER.search(template)
    assert EITHER.search(FAULTY)
    rules, tools = template.index("{{ .System }}"), template.index("{{- range .Tools }}")
    assert rules < tools < template.index("range $i, $_ := .Messages")
    actions = re.findall(r"\{\{-?\s*(.*?)\s*-?\}\}", template)
    opened = [action for action in actions if action.startswith(("if ", "range "))]
    assert len(opened) == actions.count("end") > 5


def test_an_old_model_is_mended_once(ollama: Callable[..., Ollama]) -> None:
    server = ollama(FAULTY)
    assert mend(ROOT, "jarvis-hermes3")
    call, sent = server.asked[-1]
    assert call == "create"
    assert sent["from"] == "jarvis-hermes3"  # so your other settings stay
    assert "parameters" not in sent
    assert not mend(ROOT, "jarvis-hermes3")
    assert server.calls == ["show", "create", "show"]


def test_a_template_of_your_own_stays(ollama: Callable[..., Ollama]) -> None:
    server = ollama("{{ .System }} {{ .Prompt }}")
    assert not mend(ROOT, "jarvis-hermes3")
    assert server.calls == ["show"]


def test_other_models_are_not_even_looked_at(ollama: Callable[..., Ollama]) -> None:
    server = ollama(FAULTY)
    assert not mend(ROOT, "hermes3:8b")
    assert not mend(ROOT, "jarvis-llama3.2")  # its own template has no such fault
    assert server.calls == []


def test_nothing_breaks_when_it_cannot_be_mended(
    ollama: Callable[..., Ollama], monkeypatch: pytest.MonkeyPatch
) -> None:
    ollama(None)
    assert not mend(ROOT, "jarvis-hermes3")
    ollama(FAULTY, works=False)
    assert not mend(ROOT, "jarvis-hermes3")

    def nobody(url: str, **_: Any) -> httpx.Response:
        raise httpx.ConnectError("no Ollama here")

    monkeypatch.setattr(httpx, "post", nobody)
    assert not mend(ROOT, "jarvis-hermes3")


def test_it_happens_when_the_model_is_loaded(
    ollama: Callable[..., Ollama], monkeypatch: pytest.MonkeyPatch
) -> None:
    server = ollama(FAULTY)
    monkeypatch.setattr("jarvis.llm.client.mend", mend)  # the tests have it switched off
    provider = ProviderSettings(base_url=f"{ROOT}/v1", model="jarvis-hermes3", keep_alive="30m")
    assert LLMClient(provider).preload("You are Jarvis.")
    assert server.calls == ["show", "create", "chat"]
    assert model_file.FOLDER.is_dir()
