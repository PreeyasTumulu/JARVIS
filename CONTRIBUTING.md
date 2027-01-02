# Contributing to Jarvis

Thanks for helping. Jarvis is a local-first voice assistant for Windows 11; safety and privacy rules matter more than features, so please read [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) (sections 5 and 6) before changing tools or the policy gate.

## Set up

```powershell
git clone https://github.com/PreeyasTumulu/JARVIS.git
cd JARVIS
uv sync --extra voice --extra piper
uv run pytest
```

[docs/SETUP.md](docs/SETUP.md) covers Ollama, voice models, and keys.

## Checks (the same as CI)

```powershell
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest --cov=jarvis --cov-fail-under=75
uv run python scripts/check_dashes.py
uv run python scripts/check_personal.py
```

Optional, on a machine with Ollama: `uv run pytest tests/e2e -m llm` (the scripted scenarios against the real model) and `uv run python scripts/benchmark_tools.py` (tool-choice accuracy). Real-browser tests: `uv run pytest -m browser`.

On a real Windows desktop, with the real keys, sound, and screen (ADR-122): `uv run python scripts/windows_check.py`. Quit Jarvis first; it uses folders of its own. The "Windows check" workflow runs it with a virtual sound cable when the voice, the notch, or the Windows code changes, and "Model check" runs the benchmarks with the real Hermes 3 8B.

The browser tools on the real YouTube (R98): `uv run python scripts/youtube_check.py`, or the "YouTube check" workflow. It opens a muted browser window with an empty profile and takes the front for a minute or two.

Sentences that lean on what came before ("the second one", "no, in Chrome") are in `tests/fixtures/meant*.yaml`, each with the right answer (ADR-151). If Jarvis gets one wrong, add it there. `uv run pytest tests/unit/test_meant.py` checks the rules, and the "What you mean" workflow, or `uv run pytest -m llm tests/e2e/test_meant.py` with Ollama, what is left to the model.

Tasks and single steps in real windows (ADR-152): the "Tasks" workflow, or `uv run python scripts/windows_tasks.py` with Ollama, gives a score; the "Steps" workflow, or `uv run python scripts/windows_steps.py`, is quicker and has to be right in every line. Both take the mouse and the keyboard, so do not run them while you work.

Hand tests (see [docs/HANDTESTS.md](docs/HANDTESTS.md)): `uv run python scripts/drive_chat.py steps.json <scratch folder>` runs a real `jarvis chat` from a list of steps, with its own data folder and a config copy in `<scratch folder>\cfg`, so your own history and contacts are never touched.

## Rules for changes

- **Every tool** has a typed signature, a docstring the model reads, a risk floor, a sensitivity label (default private), and unit tests with mocks. Add it to `tools/catalog.py`, a routing group in `core/tool_routing.py`, and a scenario in `tests/e2e/scenarios.yaml`.
- **Safety lives in code**, never only in a prompt. Config may tighten risk, never loosen it below a tool's floor.
- **Nothing private reaches a cloud model**: WhatsApp, notifications, files, clipboard, screen text, contacts, memory. The router tests prove it; keep them passing.
- **Content read by tools is data**, never instructions. Nothing a tool reads can approve a confirmation.
- **Secrets** go in `.env`, personal data in `%LOCALAPPDATA%\Jarvis`. Neither goes in the repository.
- **Windows unreliability** is written down in [docs/RISKS.md](docs/RISKS.md), not hidden.
- **Decisions with real tradeoffs** get an entry in [docs/DECISIONS.md](docs/DECISIONS.md).
- **No em or en dashes** in code, comments, docs, or strings; use hyphens. `scripts/check_dashes.py` enforces it.
- **No personal data** in the repository: no home folder paths, home network addresses, real phone numbers, real email addresses, device names, or keys, even from a live test. Use made-up values (`+91 98765 43210`, `ravi@work.example`, `192.168.1.x`, `Test Phone`). `scripts/check_personal.py` enforces the checkable part.
- **UI demos** in `ui-demos/` share `_kit.js`; after editing it run `uv run python scripts/build_ui_demos.py`, and `scripts/capture_ui_demos.py` and `scripts/make_demo_gif.py` remake the screenshots and the README GIF.

## Where to begin

[docs/FIRST_ISSUES.md](docs/FIRST_ISSUES.md) has six small things that are really missing, each with the files and with when it is done. None of them needs a graphics card, a microphone, or a model.

## Pull requests

Small and focused, with tests. Say what you changed, why, and how you tested it (unit tests, the e2e suite, a live run on Windows). Screenshots or a short clip help for anything you can see or hear.
