"""What a small ear for Hindi writes down, and what was meant (ADR-173)."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from jarvis.core.hinglish import english
from jarvis.core.hinglish_heard import NAMES, USUAL, as_meant

LIST = yaml.safe_load(
    (Path(__file__).parents[1] / "fixtures" / "hindi.yaml").read_text(encoding="utf-8")
)
SENTENCES = [row for key in ("commands", "unseen") for row in LIST[key]]


@pytest.mark.parametrize("sentence", USUAL)
def test_a_usual_sentence_is_a_command(sentence: str) -> None:
    """A wrong one in the list would pull other sentences to something that nobody can do."""
    assert english(sentence, NAMES)


@pytest.mark.parametrize("row", SENTENCES, ids=lambda row: row[1])
def test_what_was_heard_right_stays_as_it_is(row: list[str]) -> None:
    known = LIST["known"]
    for written in row[:2]:
        right = english(written, known)
        if right is not None:
            assert english(as_meant(written), known) == right


@pytest.mark.parametrize(
    ("heard", "meant"),
    [  # as the model wrote them down, from computer voices
        ("your tube hollow", "open youtube"),
        ("अब आज कम करो", "volume down"),
        ("volume फूल का दो", "set the volume to 100"),
        ("brideness बढ़ाओ", "brightness up"),
        ("गाना रुको", "pause the music"),
        ("स्क्रीन रोट लो", "take a screenshot"),
        ("lack top log करो", "lock my laptop"),
        ("मेरे notification पर हो", "read my notifications"),
        ("गाने को रोग दो", "pause the music"),
    ],
)
def test_what_was_heard_wrong(heard: str, meant: str) -> None:
    assert english(as_meant(heard), NAMES) == meant


@pytest.mark.parametrize(
    "said",
    [
        "main kal wahan gaya tha",
        "haan yaar kal milte hain phir",
        "mujhe bahut bhook lagi hai",
        "यह किताब बहुत अच्छी है",
        "open the door and let me in",
        "",
    ],
)
def test_talk_is_no_command(said: str) -> None:
    assert english(as_meant(said), NAMES) is None
