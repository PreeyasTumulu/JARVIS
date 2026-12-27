"""How well Jarvis tells a command from talk in the room (ADR-127), without a microphone.

Runs every sentence in tests/fixtures/addressed.yaml through the same code as hands-free
listening, with the real local model as the judge:

    uv run python scripts/benchmark_addressee.py             # both parts
    uv run python scripts/benchmark_addressee.py --no-model  # only the rules, in seconds

Two numbers matter. "Acted on talk" is Jarvis doing something nobody asked for. "Missed" is a
command you have to say again with "Jarvis" in front. No tool runs.
"""

from __future__ import annotations

import argparse
import asyncio
import statistics
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

import yaml
from rich.console import Console

from jarvis.app import build_app
from jarvis.config import load_settings
from jarvis.console import ConsoleChannel
from jarvis.voice.addressee import Addressee, Why

SENTENCES = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "addressed.yaml"


async def run(use_model: bool, only: str | None) -> int:
    data = yaml.safe_load(SENTENCES.read_text(encoding="utf-8"))
    parts = {
        "by hand": data,
        "by a model": data["written_by_a_model"],
        "never tuned on": data["never_tuned_on"],
    }
    if only is not None:
        parts = {name: part for name, part in parts.items() if name == only}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        settings = load_settings(include_local=False, overrides={"data_dir": folder})
        app = build_app(settings, ConsoleChannel(Console()))
        await app.services.apps.entries()  # "open calculator" needs the Start menu read once
        judge = getattr(app.services.local_model, "chance_of_yes", None)
        gate = Addressee(app.agent.is_command, judge if use_model else None)
        if use_model and judge is not None:  # loading the model is not part of the score
            await judge([{"role": "user", "content": "Say yes."}])
        for name, part in parts.items():
            wrong: list[str] = []
            why: Counter[str] = Counter()
            judged: list[float] = []
            for kind, wanted in (("ask", True), ("talk", False)):
                errors = 0
                for text in part[kind]:
                    started = time.perf_counter()
                    verdict = await gate.decide(text)
                    if verdict.why in (Why.JUDGED, Why.JUDGED_TALK):
                        judged.append(time.perf_counter() - started)
                    why[f"{kind}: {verdict.why}"] += 1
                    if verdict.for_jarvis is not wanted:
                        errors += 1
                        wrong.append(f"  {'missed' if wanted else 'ACTED ON'}: {text}")
                label = "missed" if wanted else "acted on talk"
                print(f"{name}: {label} {errors} of {len(part[kind])}")
            print(f"  {dict(why)}")
            if judged:
                print(f"  judging took {statistics.median(judged):.2f} s (median)")
            print("\n".join(wrong), flush=True)
        await app.aclose()
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-model", action="store_true", help="rules only")
    parser.add_argument("--only", choices=("by hand", "by a model", "never tuned on"))
    args = parser.parse_args()
    sys.exit(asyncio.run(run(use_model=not args.no_model, only=args.only)))
