# Hands-free listening, measured

Run on 2026-12-27 on the laptop (RTX 3050 with 4 GB, 16 GB of memory), with Hermes 3 8B as the judge. Design: ADR-127 in [DECISIONS.md](../DECISIONS.md).

## Who a sentence is for

`uv run python scripts/benchmark_addressee.py` sends written sentences through the gate. A missed command has to be said again. Acting on talk is the worse mistake.

| Sentences | Commands missed | Talk acted on |
|---|---|---|
| written by hand | 2 of 50 | 2 of 50 |
| written by Hermes | 3 of 86 | 2 of 87 |
| written by Hermes and never looked at before the run | 5 of 35 | 0 of 44 |

- **The last row is the honest one.** The rules were adjusted on the others, and afterwards on this one too ("compose ...", "how do you say ..."). A fair repeat needs new sentences.
- **Acted on:** "open the window it's hot in here" and "send me the photos later" (both have a rule now), "could you please send the monthly report to the office?", and "can you remind me to submit my fees by the end of the week?". The last two would be good commands, so words alone cannot settle them.
- **The rules alone** acted on no talk at all and left 61 commands of 100 to the model. **The model alone,** at 50 percent sure, was wrong on 11 of the 36 lines of talk it was asked about; at 90 percent, on 5.
- **Time:** nothing for a whole command, 0.6 to 0.8 s when Hermes has to judge.

## With real speech

`uv run python scripts/hands_free_selftest.py`: Windows' own voice, at the speed of a microphone, through the real speech detector, Whisper, and Hermes. The actions are only recorded.

| Said | Result | After the last word |
|---|---|---|
| "Open calculator." | done | 0.65 s |
| "Ten plus ten." | done | 0.79 s |
| "Play the song." | done | 0.57 s |
| "Set a timer for five minutes." | done | 0.89 s |
| "What is the capital of Peru?" | done, after judging | 1.09 s |
| "Find my resume." | done, after judging | 1.36 s |
| five sentences to other people in between | ignored | |

11 of 11 right, and 6 of 6 with `--typing`. Of these times 0.48 s (whole commands) or 0.8 s (the rest) is waiting to be sure that you have finished.

## In real apps

Same voice, real Calculator and Notepad, a scratch file:

| Said | What happened | After the last word |
|---|---|---|
| "Open calculator." | it opened | 3.3 s, of which 1.3 s is Calculator starting |
| "Ten plus ten." | typed into Calculator, which showed 20 | 2.2 s |
| "Type.", two sentences, "Stop typing." | both sentences in the file, word for word | |
| "Improve my prompt." | rewritten in place | 6.5 s |
| "Close calculator." | closed | 1.0 s |

## Did anything else get worse?

- **Choosing tools:** `scripts/benchmark_tools.py --models jarvis-hermes3` gives 121 of 131 right, the same as in [phase40.md](phase40.md), with a median of 3.5 s. Every command is offered the same tool groups as before. "read my screen to me" is a miss that was not there last time, and the reply to Ravi's email is right now.
- **Tests:** 1,773 unit tests and 58 scripted scenarios pass.

## What went wrong on the way

- **Hermes was not loaded.** Loading takes 8 s, the gate waited 4 s and cancelled the request, and a cancelled request cancels the loading, so the next sentence began it again. Every judged command was lost until something else loaded the model. The request now goes on by itself.
- **Notepad lost two sentences** when it had just been started (RISKS.md R90).
- **"Type that in Notepad"** typed the word "that". Such phrases go to the model again.

## Not measured

A real person, an accent, a noisy room, a film on the speakers, Hindi or Telugu mixed into English, and a whole day.
