# Indian names, measured

Run on 2026-12-30 on the laptop (RTX 3050 with 4 GB), with Whisper `small.en`. Design: ADR-169 and ADR-170 in [DECISIONS.md](../DECISIONS.md).

`uv run python scripts/benchmark_names.py --device cuda` lets Windows' two Indian English voices, Heera and Ravi, say 40 Indian names ("open the chat with Karthik", "open Karthik's chat on WhatsApp"): 80 clips. Each clip goes through both listens and the name book. All names and chats are made up (`scripts/benchmark_names.txt`).

**These are two computer voices, and the limits were set on the same clips.** They say whether a change helped. They do not say how well your own voice does.

## The person is in the list

| | Right at once | Asks, with the right name | Asks about somebody else | Not found | Wrong chat |
|---|---|---|---|---|---|
| before Phase 52, 184 chats | 38 | 2 | 0 | 39 | 1 |
| 184 chats | **65** | **11** | 4 | 0 | **0** |
| 530 chats, with surnames | **60** | **10** | 9 | 1 | **0** |

- **"Asks, with the right name"** is "Did you mean Karthik?", also when the right one is the second of two. After your answer the same sentence opens at once.
- **530 chats** are about as many names as one real WhatsApp list had. Everybody has a surname there, and only the first name is spoken.
- The row for before Phase 52 was measured on the processor, the others on the graphics card, which rounds a little differently.

## The person is not in the list

Somebody you never wrote to, or whose chat Jarvis has not seen.

| | Asks about somebody else | Not found | Wrong chat |
|---|---|---|---|
| 184 chats | 67 | 11 | 2 |
| 530 chats, with surnames | 72 | 6 | 2 |

The wrong ones sound alike: Praneeth for Pranathi. Opening the wrong chat shows it on the screen, and nothing is sent without reading the name back.

## Ordinary sentences

`--others`: 30 commands and 10 dictated sentences with both voices, first without any names and then with 184. Exactly right:

| | Without names | With names |
|---|---|---|
| commands | 44 of 60 | 45 of 60 |
| dictation | 20 of 20 | 20 of 20 |

The names do not make other commands worse. Those that are not exact are mostly small things ("set the timer for 10 minutes").

## How Whisper is told the names

48 short commands (call, message, tell; eight names; both voices), heard once:

| The hint | The verb is right | The verb and the name are right |
|---|---|---|
| no names | 45 | 34 |
| 15 names as a list at the end | 35 | 29 |
| 15 names as a list before the command words | 44 | 36 |
| **15 names inside commands** ("call A, message B, C, call D.") | **47** | **38** |

## Is it only repeating the hint?

98 clips in which Whisper wrote a name that was in the hint: 95 rightly, 3 wrongly. Below a certainty of -0.2 the clip is heard again without names, and the name has to sound like the result (70 of 100). That found all 3 wrong ones, doubted 3 right ones, and cost a second listen in 18 of the 98.

## Time

0.27 to 0.29 s for a whole clip on the graphics card, both listens included. Matching a sentence against 530 names takes about 10 ms.
