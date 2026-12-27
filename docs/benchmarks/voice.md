# Voice: speed and accuracy, Phase 40

Measured on 2026-12-25. This is a comparison of two versions of Jarvis on one slow machine, not a promise about yours: a cloud machine with two processor cores, no GPU, Linux. The model is the real `small.en` that Jarvis ships with (int8, CPU).

**The clips.** 110 synthetic recordings made with Piper: 64 commands, 30 dictations with pauses between the sentences, and 16 sentences full of names and tools. A third or more use voices trained on Indian speakers of English, the rest American and other accents, with background noise at 30, 20, and 12 dB. No real person was recorded, so read the error rates as a comparison.

**The method.** Every clip is played in real time into the code that runs while a key is held, and the clock runs from letting go until the text is there. "Before" is `phase/35-faster-local`.

## The wait after you let go

| | Before: typical | longest | After: typical | longest |
|---|---|---|---|---|
| Commands (64, about 2 s each) | 2.98 s | 69.25 s | 0.47 s | 3.23 s |
| Dictation (15, about 13 s each) | 2.60 s | 3.19 s | 0.81 s | 1.28 s |
| Long dictation (4, about 26 s each) | 29.87 s | 39.73 s | 0.48 s | 0.57 s |

"Typical" is the median. A command Whisper is unsure of gets its careful second pass, which is where the longest ones come from. On top of this, text of up to 200 characters used to be typed at 12 ms a character (up to 2.4 s more); it is now pasted.

## Word error rate

| | Before | After |
|---|---|---|
| Commands | 14.7% | 13.2% |
| Dictation | 3.9% | 3.7% |
| Long dictation | 16.3% | 9.0% |
| Names and tools, without `[dictation] words` | 29.6% | 30.9% |
| Names and tools, with them | not possible | 8.6% |

Names spelled right: 11 of 34 without your words, 31 of 34 with them.

## How short the window can be

64 commands, one quick pass, no second look:

| Window | Word error rate | Time per command |
|---|---|---|
| 30 s, as Whisper was trained | 17.8% | 1.63 s |
| the clip plus 1 s | 56 to 69%, in loops | 0.20 s |
| the clip plus 2 s | 50 to 69%, in loops | 0.24 s |
| the clip plus 3 s | 22.1% | 0.23 s |
| 8 s | 19.8% | 0.32 s |
| 10 s | 20.9% | 0.41 s |

With the command hint and the careful second pass, 10 s ends up level with the full window.

## Starting `jarvis serve`

Same machine, three runs each, real Whisper and Piper, a fake microphone, no Ollama:

| Ready after | Before | After |
|---|---|---|
| The hotkeys | 5.1 s | 0.6 to 1.1 s |
| The server and the chat window | 5.5 s | 1.4 to 2.1 s |
| Whisper | 2.9 s | 2.9 to 3.9 s |

## Commands that need no language model

46 of the 127 commands in `scripts/benchmark_tools.py` as it was, against 8 before. Each saves a trip through Hermes, about 2.8 s on the laptop (ADR-109).

## A call through the notetaker

One minute of two synthetic people taking turns, real Whisper and speech detection, the other side leaking into the microphone at a quarter of its loudness: every turn was given to the right person, the leak was written only once, and the word error rate was 1.9% for the other side and 11% for yours (an Indian English voice).

## Not measured

Your voice, your microphone, a GPU, and a real call. Real Windows and the summaries Hermes writes are in [HANDTESTS.md](../HANDTESTS.md) (40.9 to 40.18). For your own voice: `uv run python scripts/benchmark_stt.py --record`, then `--mine`.
