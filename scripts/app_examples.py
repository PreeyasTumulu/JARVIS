"""Examples for teaching a small model the app commands: every sentence of every app file with the
call it stands for, one JSON object per line, as training tools read them (ADR-202).

The sentences come only from config/apps and from your own files, never from anything you said.

Usage:
    uv run python scripts/app_examples.py --out examples.jsonl --each 40
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from jarvis.tools.apps.commands import call_of
from jarvis.tools.apps.packs import Hit, Pack, load, spoken

WORDS = ("the budget for March", "login", "Charminar", "Ravi", "blue whales", "the last invoice")


def examples(pack: Pack, each: int, chance: random.Random) -> Iterator[dict[str, Any]]:
    """Up to `each` ways of saying every command. All of them would teach the model to copy."""
    for name, command in pack.commands.items():
        ways = [way for template in command.say for way in spoken(template)]
        for way in chance.sample(ways, min(each, len(ways))):
            words = ""
            if command.fills:
                words = str(chance.randint(1, 200)) if "{n}" in way else chance.choice(WORDS)
            said = way.replace("{n}", words).replace("{words}", words)
            tool, args = call_of(Hit(pack, name, words))
            call = {"type": "function", "function": {"name": tool, "arguments": json.dumps(args)}}
            yield {
                "messages": [
                    {"role": "system", "content": f"The app in front is {pack.name}."},
                    {"role": "user", "content": said},
                    {"role": "assistant", "content": "", "tool_calls": [call]},
                ]
            }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=Path("examples.jsonl"))
    parser.add_argument("--each", type=int, default=40)
    parser.add_argument("--own", type=Path, help="a folder with app files of your own")
    args = parser.parse_args()
    chance = random.Random(0)  # the same examples every time
    rows = [row for pack in load(args.own).packs for row in examples(pack, args.each, chance)]
    chance.shuffle(rows)
    with args.out.open("w", encoding="utf-8", newline="\n") as file:
        file.writelines(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    print(f"{len(rows)} examples in {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
