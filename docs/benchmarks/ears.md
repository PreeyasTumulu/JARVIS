# Two ears for English, measured

Run on 2027-01-02 on GitHub's Windows machines (four processor cores, no graphics card). Design: ADR-203 in [DECISIONS.md](../DECISIONS.md), limits: R123 in [RISKS.md](../RISKS.md).

Whisper `small.en` was the only ear for English. The question was whether another free model hears commands better, and sooner on a PC without a graphics card.

| What is played | From | Licence |
|---|---|---|
| 511 commands read aloud by people: timers, alarms, sums, units | [Timers and Such](https://zenodo.org/record/4623772) | CC0 |
| 481 everyday sentences for Jarvis, once in quiet and once with people talking | nine computer voices, seven of them trained on Indian speakers of English | per voice |
| 280 sentences with a person's name | the same seven voices, a made-up list of 184 chats | |
| 118 sentences from books | [LibriSpeech](https://www.openslr.org/12/) | CC BY 4.0 |
| 160 sentences from Indian university lectures | [NPTEL](https://github.com/AI4Bharat/NPTEL2020-Indian-English-Speech-Dataset) | CC BY-SA |

"Right" means that the same command would have run as for the sentence in writing, with its numbers. That is stricter than counting words: one wrong number is one wrong command.

## Commands

| | Right command | Words wrong | Middle time | Slowest in 20 |
|---|---|---|---|---|
| **People, 511 clips** | | | | |
| Whisper alone | 86.9% | 5.8% | 399 ms | 1,768 ms |
| The new ear alone | 90.6% | 4.0% | 278 ms | 407 ms |
| **The new ear, and Whisper when no rule knows it** | **92.8%** | 3.6% | 282 ms | 753 ms |
| Whisper, and the new ear when no rule knows it | 93.0% | 4.3% | 409 ms | 1,847 ms |
| **Everyday sentences, quiet, 300 with a rule** | | | | |
| Whisper alone | 81.7% | 8.6% | 681 ms | 3,198 ms |
| The new ear alone | 82.0% | 7.1% | 289 ms | 431 ms |
| **Both, new ear first** | **87.7%** | 5.7% | 412 ms | 3,382 ms |
| Both, Whisper first | 87.7% | 6.1% | 717 ms | 3,465 ms |
| **The same with people talking** | | | | |
| Whisper alone | 64.7% | 22.9% | 976 ms | 3,945 ms |
| The new ear alone | 67.7% | 21.5% | 301 ms | 444 ms |
| **Both, new ear first** | **77.3%** | 18.7% | 614 ms | 3,716 ms |
| Both, Whisper first | 76.3% | 18.1% | 1,196 ms | 4,142 ms |

- **The gain is in asking twice.** Each ear alone is wrong about other sentences than the other one, and a rule that knows a sentence is a good judge of which of them heard it right.
- **Who goes first** makes no difference to what is right, only to the time. So on a PC without a graphics card the new ear goes first, and with one, where Whisper needs about 135 ms, Whisper does.
- **Asking Whisper only when the new ear is unsure** was tried with three limits and is worse: at best 84.7% in quiet instead of 87.7%. A wrong word often comes with full certainty.
- **The price:** of 181 sentences that no rule knows, a rule took 1 in quiet after all, and 10 with people talking (4 with Whisper alone). So next to other people a question becomes a command a little more often. What sends, deletes, or buys still asks first.
- **When both are wrong** it is mostly one short word: a number, or the first word of the sentence.

## Names

280 sentences such as "message Karthik".

| | Right person | Wrong person | Middle time |
|---|---|---|---|
| Whisper alone, told who you know | 121 | 3 | 1,632 ms |
| The new ear, and Whisper when somebody is named | 132 | 2 | 1,268 ms |

In the rest Jarvis asks who is meant. The new ear cannot be told any names, so whenever somebody is named, Whisper decides.

## Dictation

Words wrong:

| | Whisper | The new ear |
|---|---|---|
| Books, read by Americans | 3.6% | 2.0% |
| Indian university lecturers | 18.4% | 18.9% |

For Indian English they are equal, and Whisper can be told your own words. So dictation stays with Whisper, and only the words shown while you speak come from the new ear.

## What it costs

- **A download of 489 MB,** once.
- **About 1 GB of memory** while Jarvis runs (957 to 1,121 MB measured). Whisper needs 325 to 395 MB. That is why it is off until you ask for it.
- **The processor** for 0.2 to 0.5 s per command.

## Being called by name

Without a key Jarvis only acts on sentences that begin with its name. Of 54 such sentences in nine voices, Whisper wrote the name in 52 and the new ear in 46 ("Javis", "Jadis", "Job is"). No rule knows a sentence that begins like that, so Whisper is asked anyway, and when only Whisper heard the name, its text is taken. Neither ear heard the name in 27 sentences without it.

## Five models side by side

The first run, each model alone, before the rules for numbers in words (ADR-201):

| | Right in quiet | Right with people talking | Words wrong, real people | Middle time, quiet |
|---|---|---|---|---|
| Whisper `small.en` with Jarvis's hints | 80.7% | 67.0% | 5.9% | 641 ms |
| **Cohere Transcribe 2.0 Nano** | **83.0%** | **71.7%** | **4.0%** | 156 ms |
| Parakeet TDT 0.6B v2 | 79.7% | 52.7% | 7.2% | 118 ms |
| Parakeet TDT 0.6B v3 | 74.0% | 55.3% | 7.1% | 128 ms |
| Canary 180M | 62.0% | 27.7% | 7.0% | 66 ms |

The quicker ones lose too much when somebody else is talking. The chosen model is [Cohere Transcribe 2.0 Nano](https://huggingface.co/istupakov/cohere-transcribe-2.0-nano-onnx) (Apache-2.0), run with [onnx-asr](https://pypi.org/project/onnx-asr/) (MIT).

**Not measured:** your PC, your voice, and a real room. On a PC with a graphics card Whisper takes about 0.14 s, so there it goes first, and the new ear is only asked when no rule knows the sentence.
