r"""How often Jarvis gets the right person: Indian names, spoken by Windows' Indian English voices.

The names and the chats are made up (benchmark_names.txt). Nothing is opened, and your own names
are never read. Each clip runs through the real speech recognition and the real name book, once
with the person in the list and once without. "asks" is right when the first name in the question
is the right one.

Usage:
    uv run python scripts/benchmark_names.py                     # both voices, some minutes
    uv run python scripts/benchmark_names.py --voice heera --part 1/4 --threads 4
    uv run python scripts/benchmark_names.py --others            # do names spoil anything else?
    uv run python scripts/benchmark_names.py --device cuda
"""

from __future__ import annotations

import argparse
import sys
import tempfile
import time
import wave
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np

from jarvis.config import load_settings
from jarvis.core.sounds import latin
from jarvis.storage.db import Database
from jarvis.tools.messaging.contacts import ContactBook, key
from jarvis.tools.messaging.names import NameBook
from jarvis.voice.stt import Transcriber

sys.path.insert(0, str(Path(__file__).parent))
from benchmark_stt import COMMANDS, wer


def _names(block: str) -> list[str]:
    return [name.strip() for name in block.partition(":")[2].replace("\n", " ").split(",")]


_blocks = Path(__file__).with_suffix(".txt").read_text(encoding="utf-8").split("\n\n")
SPOKEN, OTHERS, SURNAMES = (_names(block) for block in _blocks[1:])
SAY = ["open the chat with {}", "open {}'s chat on WhatsApp"]
DICTATED = [  # nobody is named, so a name in the text is one that nobody said
    "Please send me the report before the meeting on Thursday.",
    "I think we should move the launch to the first week of March.",
    "The kitchen needs a new tap and the door does not close.",
    "Can you check whether the train is on time today?",
    "We spent more on travel this month than we planned.",
    "The second paragraph is too long, so I cut it in half.",
    "My phone was silent, that is why I missed your call.",
    "Let us keep the old design until the new one is ready.",
    "The rain stopped an hour ago and the road is dry again.",
    "I will bring the documents and two copies of the plan.",
]


def chat_list(many: int) -> dict[str, str]:
    """Up to `many` chats, by what they are called. Above the short list everybody has a surname,
    and only the first name is spoken, as people do."""
    names = [*SPOKEN, *OTHERS]
    if many <= len(names):
        return {name: name for name in names}
    chats = {
        name: name if " " in name else f"{name} {SURNAMES[i % len(SURNAMES)]}"
        for i, name in enumerate(names)
    }
    for turn in range(1, len(SURNAMES)):
        for i, name in enumerate(OTHERS):
            if len(chats) < many and " " not in name:
                other = f"{name} {SURNAMES[(i + turn) % len(SURNAMES)]}"
                chats[other] = other
    return chats


def speak(voice: str, texts: list[str]) -> list[Any]:
    """The texts as clips, with a little noise, by one of Windows' own voices."""
    import win32com.client

    category = win32com.client.Dispatch("SAPI.SpObjectTokenCategory")
    category.SetId(r"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Speech_OneCore\Voices", False)
    tokens = category.EnumerateTokens()
    found = [tokens.Item(i) for i in range(tokens.Count)]
    token = next((t for t in found if voice in t.GetDescription().casefold()), None)
    if token is None:
        raise SystemExit(f"The voice {voice} is missing: Windows settings, Speech, English (India)")
    speaker = win32com.client.Dispatch("SAPI.SpVoice")
    speaker.Voice = token
    clips = []
    with tempfile.TemporaryDirectory() as folder:
        for i, text in enumerate(texts):
            path = str(Path(folder) / f"{i}.wav")
            stream = win32com.client.Dispatch("SAPI.SpFileStream")
            stream.Format.Type = 18  # 16 kHz, 16 bit, mono
            stream.Open(path, 3)
            speaker.AudioOutputStream = stream
            speaker.Speak(text)
            stream.Close()
            with wave.open(path) as clip:
                audio = np.frombuffer(clip.readframes(clip.getnframes()), np.int16)
            loud = audio.astype(np.float32) * (6000 / max(1, np.abs(audio).max()))
            noise = np.random.default_rng(1).normal(0, 60, len(audio))
            clips.append((loud + noise).astype(np.int16))
    return clips


def book_with(names: list[str]) -> NameBook:
    db = Database(":memory:")
    book = NameBook(db, ContactBook(db, load_settings().contacts))
    book.saw(names)
    return book


def heard_name(text: str) -> str:
    """What the tool gets: the words where the name belongs."""
    text = text.strip().rstrip(".?!")
    for cut in ("on WhatsApp", "on whatsapp", "'s chat", "s chat", " chat"):
        text = text.removesuffix(cut).strip()
    words = text.split()
    after = [i for i, word in enumerate(words) if word.casefold() in ("with", "open")]
    return " ".join(words[after[-1] + 1 :] if after else words)


def outcome(book: NameBook, text: str, name: str) -> str:
    said = heard_name(text)
    pool = book.all()
    sure = book.surely(said, pool)
    if sure is not None:
        return "right" if key(latin(sure)) == key(name) else "WRONG"
    asked = [key(latin(one)) for one in book.candidates(said, pool)]
    if not asked:
        return "not found"
    if asked[0] == key(name):
        return "asks"
    return "asks, second" if key(name) in asked else "asks, wrong"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--voice", choices=["heera", "ravi"], action="append")
    parser.add_argument("--part", default="1/1", help="which share of the names: 2/4")
    parser.add_argument("--threads", type=int, default=0)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--model", default="")
    parser.add_argument("--chats", type=int, default=0, help="a longer list, such as 530")
    parser.add_argument("--others", action="store_true", help="commands and dictation, no names")
    parser.add_argument("--show", action="store_true", help="every sentence as it was heard")
    args = parser.parse_args()
    settings = load_settings()
    change = {"stt_device": args.device, "stt_cpu_threads": args.threads}
    if args.model:
        change["stt_model"] = args.model
    cfg = settings.voice.model_copy(update=change)
    part, parts = map(int, args.part.split("/"))
    called = chat_list(args.chats)
    chats = list(called.values())
    first = Transcriber(cfg, settings.models_dir)
    first.load()

    def ear(book: NameBook | None) -> Transcriber:
        made = Transcriber(cfg, settings.models_dir, people=book)
        made._model, made._window = first._model, first._window
        return made

    totals: dict[str, Counter[str]] = {}
    took: list[float] = []
    for voice in args.voice or ["heera", "ravi"]:
        if args.others:
            said = [*COMMANDS, *DICTATED][part - 1 :: parts]
            for text, clip in zip(said, speak(voice, said), strict=True):
                dictated = text in DICTATED
                for label, book in (("no names", None), ("many names", book_with(chats))):
                    got = ear(book).transcribe(clip, dictation=dictated).text
                    end = "right" if wer(text, got) == 0 else "off"
                    label = f"{'dictation' if dictated else 'commands'}, {label}"
                    totals.setdefault(label, Counter())[end] += 1
                    if args.show or end == "off":
                        print(f"  {label:24}{text} | {got}")
            continue
        names = SPOKEN[part - 1 :: parts]
        said = [SAY[(SPOKEN.index(name) + (voice == "ravi")) % 2].format(name) for name in names]
        for name, clip in zip(names, speak(voice, said), strict=True):
            gone = book_with([chat for chat in chats if chat != called[name]])
            for label, book in (("in the list", book_with(chats)), ("not in the list", gone)):
                began = time.perf_counter()
                text = ear(book).transcribe(clip).text
                took.append(time.perf_counter() - began)
                end = outcome(book, text, called[name])
                totals.setdefault(label, Counter())[end] += 1
                if args.show or end == "WRONG":
                    print(f"  {label:16}{name:15}{end:13}{text}")
    for label, counts in totals.items():
        print(f"{label}: " + ", ".join(f"{n} {what}" for what, n in counts.most_common()))
    if took:
        print(f"{sum(took) / len(took):.2f} s each")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
