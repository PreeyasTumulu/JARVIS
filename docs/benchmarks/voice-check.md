# Whose voice it is, measured

Run on 2026-12-30. Design: ADR-171 and ADR-172 in [DECISIONS.md](../DECISIONS.md), limits and weak points: R109 in [RISKS.md](../RISKS.md).

`scripts/benchmark_voice.py` plays "learn my voice" with recordings of real people: five clips of 2.5 seconds of speech from each person, and then other clips of the same person and of everybody else. It runs on GitHub (`.github/workflows/voice.yml`), because the recordings are not to be on your PC.

| Collection | People | Licence |
|---|---|---|
| [LibriSpeech](https://www.openslr.org/12/) dev-clean: English readers, each at home with a microphone of their own | 40 | CC BY 4.0 |
| [OpenSLR 66](https://www.openslr.org/66/): Telugu men, recorded for one project | 20 | CC BY-SA 4.0 |
| the same, Telugu women | 24 | CC BY-SA 4.0 |
| [Speech Commands](https://arxiv.org/abs/1804.03209): the single word "yes" | 60 | CC BY 4.0 |

## At the limits Jarvis uses

Each cell: how many of your own clips are turned away / how many of other people's are let in.

| Speech, and its limit | English readers | Telugu men | Telugu women |
|---|---|---|---|
| 1 s, 0.45 | 3.4% / 0.1% | 0.6% / 1.7% | 0.0% / 5.0% |
| 2 s, 0.50 | 0.0% / 0.0% | 0.0% / 1.5% | 0.0% / 3.7% |
| 4 s, 0.55 | 0.3% / 0.0% | 0.0% / 1.1% | 0.0% / 2.9% |
| **others talk in the background,** 1 s | 29.7% / 0.1% | 11.2% / 1.4% | 19.3% / 2.6% |
| 2 s | 7.8% / 0.1% | 0.6% / 1.3% | 2.6% / 2.6% |
| 4 s | 0.9% / 0.0% | 0.0% / 0.9% | 3.1% / 2.2% |

- **In a quiet room** you are hardly ever turned away. With people or a television behind you, a command of one second often is, and one of two seconds rarely.
- **The background is 10 dB quieter than you,** which is a lively room. Your five sentences were read in quiet.
- **The Telugu columns are the hard case,** and closer to a visitor at your PC: the same sex, the same language, and recordings made alike.

## Why the English numbers were not enough

The first limits (0.32, 0.38, 0.42) came from the English readers alone, and let in 1 to 2 of 100 clips there. With the Telugu speakers they let in 9 to 27 of 100. Why these speakers are so much closer to each other was not measured. Likely reasons are that they were recorded alike, and the English readers each with a microphone of their own, and that the network learned mostly from English. Both go for your PC too, so the limits are set for the harder case.

## One word

"Yes" is half a second long. The limit there is 0.30.

| The five sentences | your own "yes" turned away | others let in |
|---|---|---|
| ordinary sentences only | 18.8% | 1.1% |
| the last one says "yes" three times | **11.7%** | 1.0% |
| the same, others talking in the background | 34.3% | 0.7% |

So the fifth sentence says it three times. When a "yes" is turned away, Jarvis asks for "yes, go ahead", which is a second long.

## Your own microphone

The user's 17 old wake word recordings, with only the scores printed: any four "Hey Jarvis" with a sentence each and one sentence more as the five, the rest as commands, 25 times.

| | Speech | Lowest score | Middle | Turned away |
|---|---|---|---|---|
| "Hey Jarvis" alone | 0.6 s | 0.33 | 0.63 | none |
| a sentence | 1.7 s | 0.50 | 0.75 | none |
| both together | 2.3 s | 0.59 | 0.83 | none |

They were recorded on one day, so this says nothing yet about a cold or another room.

## The whole way

`uv run python scripts/your_voice_selftest.py` lets one of Windows' two Indian voices read the five sentences and give commands, and the other one be the visitor, both ways round. It uses the real speech detector, Whisper, the wake word, and Hermes.

| | Result |
|---|---|
| the five sentences | 31 and 34 s, every one taken the first time |
| the wake word learns from them | 4 and 5 s, in the background |
| your commands, hands-free and after "Hey Jarvis" | 16 of 16 done |
| the visitor's | 0 of 16 done |
| your "yes" / the visitor's, twice | counts / does not |

Two computer voices are easier to tell apart than two people. This shows that the parts work together, not how good they are.

## The wake word

Trained on four of the five sentences instead of two minutes of recordings, with the two voices and noise: Heera's "Hey Jarvis" was caught 4 of 10 times before and 10 of 10 after, Ravi's 10 of 10 both times. "Hey Charles" and the like woke it 0 to 2 times in 10.

## Time and memory

On the laptop's processor, two threads: 23 ms for one second of speech, 47 ms for two, 89 ms for four. Whisper takes longer for the same clip and runs beside it. About 70 MB of memory, none on the graphics card.
