# The orb

One shape says what Jarvis is doing, on the PC's notch and on the phone. It is 96 dots and three ways to arrange them. Every state is a blend of the three, so a change is a smooth move and never a cut.

| Arrangement | What it looks like | Meaning |
|---|---|---|
| Sphere | dots spread evenly over a slowly turning ball | at rest, listening, speaking |
| Orbits | three crossing ellipses, each a bright leader with a fading trail | thinking, working |
| Ring | 24 lit dots in a flat circle | waiting for your yes |

## States

The numbers live in `LOOKS` in [`src/jarvis/notch/orb.py`](../src/jarvis/notch/orb.py) and in `OrbState` in [`android/.../core/Orb.kt`](../android/app/src/main/java/io/github/preeyastumulu/jarvis/core/Orb.kt). A test (`test_the_phone_draws_the_same_orb`) fails if they drift apart.

| State | Sphere | Orbits | Ring | Colour | Spin | Size |
|---|---|---|---|---|---|---|
| idle | 1 | 0 | 0 | `#96A0C8` | 0.35 | 0.72 |
| listening | 1 | 0 | 0 | `#62D6FF` | 0.9 | 0.70 |
| thinking | 0 | 1 | 0 | `#B098FF` | 0.6 | 0.90 |
| working | 0 | 1 | 0 | `#5CE1BE` | 1.4 | 0.90 |
| confirm | 0 | 0 | 1 | `#FFBE5C` | 0.5 | 0.84 |
| speaking | 1 | 0 | 0 | `#78EBAA` | 0.7 | 0.76 |
| error | 1 | 0 | 0 | `#FF7070` | 0.2 | 0.72 |

## Pictures

While a tool works, the dots leave their arrangement and form a picture: a letter, a clock, a folder, a magnifier, and so on, and a check mark when it worked (ADR-162). The lines are in [`src/jarvis/notch/icons.py`](../src/jarvis/notch/icons.py) on a grid of 24 by 24, with the tools that use them. The dots are spread evenly along the lines, the lowest dots go to the lowest places, and some fly ahead of the others. The phone does not have the pictures yet.

## The recipe

- **Sphere:** dot `i` sits at height `1 - 2(i + 0.5) / 96` and at an angle of `i` times the golden angle. The ball leans 0.42 radians towards you.
- **Orbits:** dot `i` belongs to orbit `i mod 3`. The orbits turn at 2.6, -2.1, and 3.1 radians a second, open 0.36 radians towards you, and are rotated 0, 60, and 120 degrees. Each dot trails the one before it and is fainter.
- **Ring:** the dots stand in a circle that breathes by 6 percent. Three of every four fade out, so it reads as dots and not as a line.
- **Movement:** every value moves towards its target by `1 - e^(-speed * dt)` a frame, which looks the same at 15 or 120 frames a second. Your voice swells it quickly (18) and lets it settle slowly (6).
- **An error** shakes it once from side to side.
- **Without movement** (Windows' Animation effects are off) it does not turn, swell, or shake. Shape and colour still tell the state.

See every state: `uv run jarvis notch preview --out notch.png` (any machine), or `uv run jarvis notch demo` on Windows.
