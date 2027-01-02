"""The check before a merge: no check on GitHub may be red, missing, or older than its files."""

from __future__ import annotations

from typing import Any

from scripts.merge_check import paths_of, touches, verdict

WORKFLOW = """name: Model check
on:
  push:
    branches: ["phase/**"]
    paths:
      - "src/jarvis/tools/ui/**"
      - ".github/workflows/model-check.yml"
  workflow_dispatch:
"""


def run(status: str = "completed", conclusion: str = "success") -> dict[str, Any]:
    return {"status": status, "conclusion": conclusion, "html_url": "https://example.com/1"}


def test_the_files_that_start_a_check_are_read() -> None:
    paths = paths_of(WORKFLOW)
    assert paths is not None
    assert paths == ["src/jarvis/tools/ui/**", ".github/workflows/model-check.yml"]
    files = ["src/jarvis/tools/ui/operate.py", "docs/RISKS.md"]
    assert touches(files, paths) == files[:1]
    any_push = paths_of('on:\n  push:\n    branches: [main, "phase/**"]\n')
    assert any_push == []
    assert touches(files, any_push) == files
    for other in ("on:\n  workflow_dispatch:\n", "on:\n  push:\n    branches: [main]\n"):
        assert paths_of(other) is None


def test_only_a_green_and_current_check_is_fine() -> None:
    assert verdict(run(), []) == (True, "green")
    for answer in (
        verdict(None, []),
        verdict(run(status="in_progress", conclusion=""), []),
        verdict(run(conclusion="failure"), []),
        verdict(run(), ["src/jarvis/tools/ui/operate.py"]),
    ):
        assert not answer[0]
