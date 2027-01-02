"""Who "I" is: facts are kept about "the user", and said back as "you" (ADR-193)."""

from __future__ import annotations

import pytest

from jarvis.core.persons import about_user, to_you


@pytest.mark.parametrize(
    ("said", "kept", "told"),
    [
        ("I prefer tea", "The user prefers tea", "You prefer tea"),
        ("my manager is Ravi", "The user's manager is Ravi", "Your manager is Ravi"),
        ("I park my car on level 3", "The user parks their car on level 3",
         "You park your car on level 3"),
        ("I'm allergic to nuts", "The user is allergic to nuts", "You are allergic to nuts"),
        ("I've two dogs", "The user has two dogs", "You have two dogs"),
        ("I don't like coriander", "The user doesn't like coriander",
         "You don't like coriander"),
        ("I can't eat gluten", "The user can't eat gluten", "You can't eat gluten"),
        ("I usually wake up at 6", "The user usually wakes up at 6",
         "You usually wake up at 6"),
        ("I parked on level 3", "The user parked on level 3", "You parked on level 3"),
        ("I need glasses when I read", "The user needs glasses when they read",
         "You need glasses when you read"),
        ("I study physics", "The user studies physics", "You study physics"),
        ("I watch cricket", "The user watches cricket", "You watch cricket"),
        ("I go out with my brother", "The user goes out with their brother",
         "You go out with your brother"),
        ("I like it when I'm alone", "The user likes it when they are alone",
         "You like it when you are alone"),
        ("I was born in 1999", "The user was born in 1999", "You were born in 1999"),
        ("I\u2019ll be 30 in May", "The user will be 30 in May", "You will be 30 in May"),
        ("the wifi password is on my fridge", "The wifi password is on the user's fridge",
         "The wifi password is on your fridge"),
        ("my sister visits me in May", "The user's sister visits the user in May",
         "Your sister visits you in May"),
        ("my sister said they are late", "The user's sister said they are late",
         "Your sister said they are late"),
        ("our anniversary is on 5 May", "The user's anniversary is on 5 May",
         "Your anniversary is on 5 May"),
        ("Mom's birthday is on 5 May and I should call her",
         "Mom's birthday is on 5 May and the user should call her",
         "Mom's birthday is on 5 May and you should call her"),
        ("The user prefers tea", "The user prefers tea", "You prefer tea"),
        ("the bins go out on Tuesday", "the bins go out on Tuesday",
         "The bins go out on Tuesday"),
        ("we live near the lake", "we live near the lake", "We live near the lake"),
    ],
)  # fmt: skip
def test_a_fact_about_you(said: str, kept: str, told: str) -> None:
    assert about_user(said) == kept
    assert about_user(kept) == kept
    assert to_you(kept) == told
