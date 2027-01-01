# First issues

Small gaps that are real, each a good first change: it touches few files, can be tested without special hardware, and somebody will notice it. Each block is the text of one issue, with the label `good first issue`. They are written here first so that they can be read before they are opened.

[CONTRIBUTING.md](../CONTRIBUTING.md) says how to run the checks. None of these needs a graphics card, a microphone, or a model.

## 1. "What time is it in Tokyo?"

Jarvis knows the time here and nowhere else.

- **Where:** `src/jarvis/tools/system/clock.py`. The weather tool already turns the name of a place into coordinates and a time zone (`src/jarvis/tools/data/weather.py`); `zoneinfo` does the rest.
- **Done when:** "what time is it in Tokyo" and "is it morning in New York" are right in summer and in winter, a place that does not exist gets a plain sentence, and the tests use a fixed clock.

## 2. "How many miles are five kilometres?"

Currencies can be converted, units cannot, so the language model guesses.

- **Where:** a new `src/jarvis/tools/data/units.py`, next to `currency.py`, and its place in `tools/catalog.py` and `core/tool_routing.py`.
- **Done when:** length, weight, volume, and temperature work in both directions, also in words ("five and a half pounds in kilos"), and it says so when two units do not fit together.

## 3. More Hindi sentences for every day

About a hundred everyday sentences work without a model. You know more ways to say them than we do.

- **Where:** `src/jarvis/core/hinglish.py`, and the sentences with their right answers in `tests/fixtures/hindi.yaml`.
- **Done when:** ten sentences that failed before work in both alphabets, and no English sentence in the tests changes its meaning.
- **Good for:** somebody who speaks Hindi at home. No need to know how the rest works.

## 4. A low battery beside the notch

Downloads, music, and appointments hang beside the notch. An empty battery does not, and it is the one that costs you work.

- **Where:** `src/jarvis/notch/around.py` looks around once a second, `src/jarvis/notch/stage.py` draws the bubbles. `tools/system/pc.py` knows the battery.
- **Done when:** below 15 percent without a charger a small bubble shows the number, it goes away when the charger is in, it can be switched off in `[notch]`, and `jarvis notch demo` shows it.

## 5. The phone's orb forms pictures too

On the PC the 96 dots gather into an envelope, a clock, or a note while a tool works. On the phone they stay on their orbits.

- **Where:** the pictures are lines in `src/jarvis/notch/icons.py`, the phone's orb is `android/app/src/main/java/io/github/preeyastumulu/jarvis/core/Orb.kt`. [ORB.md](ORB.md) has the numbers.
- **Done when:** the phone shows the same pictures for the same kinds of work, and a test compares a few dots with the PC's.

## 6. The website follows the dark mode of the PC

`site/` is always light until you tell it otherwise.

- **Where:** `site/jarvis.js`, `setTheme`, and `prefers-color-scheme`.
- **Done when:** it starts dark where the PC is dark, the sentence says "light" then, and "undo that" still works.
