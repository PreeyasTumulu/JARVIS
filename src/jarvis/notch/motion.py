"""Springs: how everything in the notch moves (ADR-161).

A spring has a goal and a speed, so it can be sent somewhere else half way and carries on from
where it is, as fast as it was going. That is what makes the notch feel like one thing and not a
row of clips. The two numbers are the ones Apple's designers use: `response` is about how long it
takes in seconds, `damping` is 1 for no bounce and less for more.

The movement is worked out exactly and not in small steps, so it is the same at 30 and at 144
pictures a second.
"""

from __future__ import annotations

import math

TURN = 2 * math.pi


class Spring:
    __slots__ = ("damping", "goal", "response", "speed", "value")

    def __init__(self, value: float, response: float = 0.32, damping: float = 0.8) -> None:
        self.value = self.goal = float(value)
        self.speed = 0.0
        self.response, self.damping = response, damping

    def go(self, goal: float, response: float = 0.0, damping: float = 0.0) -> None:
        """Head for a new goal, from here and at the speed it has now."""
        self.goal = float(goal)
        self.response = response or self.response
        self.damping = damping or self.damping

    def jump(self, value: float) -> None:
        self.value = self.goal = float(value)
        self.speed = 0.0

    @property
    def still(self) -> bool:
        return self.value == self.goal and self.speed == 0.0

    def step(self, dt: float) -> float:
        if dt <= 0 or self.still:
            return self.value
        pace = TURN / self.response
        away = self.value - self.goal
        if self.damping >= 1:
            push = self.speed + pace * away
            fade = math.exp(-pace * dt)
            away, speed = (away + push * dt) * fade, (self.speed - pace * push * dt) * fade
        else:
            swing = pace * math.sqrt(1 - self.damping**2)
            drag = pace * self.damping
            side = (self.speed + drag * away) / swing
            fade = math.exp(-drag * dt)
            cos, sin = math.cos(swing * dt), math.sin(swing * dt)
            speed = fade * (self.speed * cos - (drag * side + swing * away) * sin)
            away = fade * (away * cos + side * sin)
        # Close enough that nobody can see it: stop, so that a settled notch need not be drawn.
        if abs(away) < 0.01 and abs(speed) < 0.5:
            away = speed = 0.0
        self.value, self.speed = self.goal + away, speed
        return self.value


def towards(now: float, goal: float, dt: float, pace: float) -> float:
    """Close a share of the distance, the same at any frame rate: for fades and colours."""
    near = goal + (now - goal) * math.exp(-pace * dt)
    return goal if abs(near - goal) < 0.004 else near


def share(value: float, low: float = 0.0, high: float = 1.0) -> float:
    """How far `value` is on its way from low to high, never outside 0 to 1."""
    return min(1.0, max(0.0, (value - low) / (high - low)))
