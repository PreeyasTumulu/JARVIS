"""Jarvis's own models at Ollama, as the files in config/ollama describe them (ADR-197).

The template decides what a model gets to read. The one that Hermes 3 brings along leaves out the
rules as soon as tools are offered. So Jarvis brings its own, and mends a model made before that.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from jarvis.config import REPO_ROOT

log = logging.getLogger(__name__)

FOLDER = REPO_ROOT / "config" / "ollama"
FILES = {
    "jarvis-hermes3": "hermes3-8b",
    "jarvis-hermes3-3b": "hermes3-3b",
    "jarvis-llama3.2": "llama3.2-3b",
    "jarvis-qwen3": "qwen3-4b",
}
# "The tools, or else the rules": only the faulty template says that. One of your own stays.
EITHER = re.compile(r"\{\{-?\s*else if \.System\s*-?\}\}")


def recipe(alias: str) -> dict[str, Any] | None:
    """What makes this model, for Ollama's /api/create, or None when it is none of Jarvis's."""
    name = FILES.get(alias.removesuffix(":latest"))
    if name is None:
        return None
    text = (FOLDER / f"{name}.Modelfile").read_text(encoding="utf-8")
    source = re.search(r"^FROM (\S+)$", text, re.M)
    assert source is not None, name
    settings = re.findall(r"^PARAMETER (\S+) (\S+)$", text, re.M)
    made: dict[str, Any] = {
        "model": alias,
        "from": source[1],
        "parameters": {key: float(n) if "." in n else int(n) for key, n in settings},
        "stream": False,
    }
    template = re.search(r'^TEMPLATE """(.*?)"""$', text, re.M | re.S)
    return {**made, "template": template[1]} if template else made


def mend(root: str, alias: str) -> bool:
    """Give a model that was made with the faulty template the right one. Nothing is downloaded,
    and its other settings stay as they are. Blocking; True when it was needed and worked."""
    import httpx

    made = recipe(alias)
    if made is None or "template" not in made:
        return False
    try:
        shown = httpx.post(f"{root}/api/show", json={"model": alias}, timeout=10)
        if shown.status_code >= 400 or not EITHER.search(str(shown.json().get("template"))):
            return False
        change = {"model": alias, "from": alias, "template": made["template"], "stream": False}
        httpx.post(f"{root}/api/create", json=change, timeout=60).raise_for_status()
    except (httpx.HTTPError, ValueError) as exc:
        log.warning("The template of %s could not be changed: %s", alias, exc)
        return False
    log.info("The model %s now reads the rules together with the tools", alias)
    return True
