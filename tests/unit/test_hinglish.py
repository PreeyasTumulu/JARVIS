"""Hindi and Hinglish commands as the English that Jarvis knows (ADR-173)."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from jarvis.core.hinglish import english, is_hindi
from jarvis.core.sounds import alike

LIST = yaml.safe_load(
    (Path(__file__).parents[1] / "fixtures" / "hindi.yaml").read_text(encoding="utf-8")
)
KNOWN = LIST["known"]


@pytest.mark.parametrize(("hindi", "typed", "meant"), LIST["commands"])
def test_a_command_means_the_same_in_both_scripts(hindi: str, typed: str, meant: str) -> None:
    in_letters, as_typed = english(hindi, KNOWN), english(typed, KNOWN)
    assert as_typed is not None
    assert as_typed.casefold() == meant
    assert in_letters is not None
    assert in_letters.split()[0].casefold() == meant.split()[0]
    assert alike(in_letters, meant) > 85  # names and your own words are spelled by letter


@pytest.mark.parametrize("text", LIST["no_rule"])
def test_what_no_rule_knows_is_hindi_and_left_alone(text: str) -> None:
    assert is_hindi(text)
    assert english(text, KNOWN) is None


@pytest.mark.parametrize("text", LIST["english"])
def test_english_is_never_taken_for_hindi(text: str) -> None:
    assert english(text, KNOWN) is None
    assert not is_hindi(text)
