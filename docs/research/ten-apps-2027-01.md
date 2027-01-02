# The ten apps where a voice helps most

Written on 2 January 2027. The question was: which apps should Jarvis know as well as it knows Claude's, and how does it learn them?

## 1. The short answer

| # | App | Why it is on the list | What Jarvis knows now |
|---|---|---|---|
| 1 | **Documents:** Word, Google Docs | the largest single use of agents that work in a browser (12% with sheets and slides) | 35 and 31 commands, next to dictation into any app |
| 2 | **Email:** Gmail | second largest (11%), and first in private use | 19 commands, next to writing, reading, and answering mail |
| 3 | **YouTube** | 7% of all agent tasks, 11% of the private ones; 573 million users in India | 15 commands, next to searching, playing, and skipping |
| 4 | **WhatsApp** | the messenger of India, and it cannot be used with your hands full | its own tools since Phase 44: read, answer, write, call |
| 5 | **Code:** VS Code, Cursor, and others | first among editors (71% of developers) | 39 commands, next to git, Docker, and Claude Code |
| 6 | **Sheets:** Excel, Google Sheets | many small steps with hard-to-remember keys | 23 and 14 commands, next to sums, sorting, and charts |
| 7 | **Meetings:** Teams, Zoom, Google Meet | Teams is the most used work app in DeskTime's numbers; "mute me" must work from behind other windows | 13, 16, and 12 commands, next to the notetaker |
| 8 | **Maps:** Google Maps | 2% of agent tasks; on the phone the clearest case for a voice | 20 commands |
| 9 | **Music:** Spotify | used all day behind other work | 12 commands, next to playing by name |
| 10 | **Files:** File Explorer and Windows itself | what every other task begins and ends with | 16 commands, next to finding, moving, and tidying |
| + | **Slides:** PowerPoint, Google Slides | while you present, your hands are away from the keyboard | 19 and 14 commands |

**Next in line,** and why not yet: LinkedIn (29.6% of agent tasks at work, but its rules forbid programs that act in it, so only opening and searching pages is possible), Amazon and Flipkart (searching, never buying), Notion, Canva, and Coursera. Somebody who uses one of them can write its file in ten minutes ([APPS.md](../APPS.md)).

## 2. How the ten were chosen

Three things had to come together: many people use it, a voice is better there than a mouse, and Jarvis can do it reliably.

- **What people give to agents.** A study of a browser with an agent in it ([Perplexity and Harvard](https://arxiv.org/html/2512.07828v2)) counted tasks by site: Google's documents, sheets, and slides 12.0%, email 11.2%, LinkedIn 9.4%, YouTube 7.0%, Amazon 3.5%, Instagram 2.6%, messengers 2.5%, maps 2.2%, Coursera 2.0%. By purpose, productivity 36% and learning 21%.
- **What people use.** [DataReportal](https://datareportal.com/reports/digital-2027-india) has YouTube at 573 million users in India. [DeskTime](https://desktime.com/blog/block-facebook-at-work/) found Teams the most used productive app of 2025 among 50,000 users. [Rize](https://rize.io/blog/top-work-apps-2026-W33) had Claude first and Chrome second in a week of August 2026. VS Code leads the [Stack Overflow survey of 2026](https://visualstudiomagazine.com/articles/2026/10/06/stack-overflow-2026-survey-vs-code-leads-visual-studio-takes-third.aspx).
- **What can be done reliably.** Keys are best: makers publish them and seldom move them. An address comes next. A button by its name is last, because names change.

**How far to trust it:** the first study is one company's product, and its users are not everybody. Nobody publishes how long people spend in Word or Excel. Banks, shops, and anything that pays were left out on purpose: Jarvis never buys.

## 3. How Jarvis learns an app

Claude's app was taught with code of its own, more than five hundred lines. That does not scale to ten apps, or to the one app that matters to you and to nobody else. So an app is now a file: how it is recognized, what people say in it, and what that does (ADR-202).

**What it brought,** measured with one sentence for each of 296 commands and its app in front: before, 277 of them went to the language model, which had to find a button or a key by itself and took seconds. Now none does.

## 4. Would training a model be better?

The same files can teach a model: `scripts/app_examples.py` writes about 5,000 examples. Three ways, and what speaks for each:

| | What it is | For | Against |
|---|---|---|---|
| **A. Files only** (what is built) | rules read the sentence | at once, never wrong about a key, no graphics card, anyone can change them | only wordings that somebody thought of |
| **B. A very small model for app commands** | Google's FunctionGemma with 270 million parameters, trained on the examples | understands wordings nobody wrote down; runs in a few hundred MB | before training 58%, after it 85% right on [Google's own test](https://deepmind.google/models/gemma/functiongemma/): one in seven wrong, where the files are at 100% |
| **C. Hermes or a successor, trained further** | a model of 3 to 8 billion parameters with these examples added | one model for everything | a day on a rented or free graphics card for every attempt, and it can get worse at the rest: one published [example](https://huggingface.co/sukhrobnurali/tooltuned-qwen-3.5-4b) of a 4B model fell from 87% to 79% on a common test after training |

**Recommendation:** stay with A, and use the model for what the files do not know. B is worth a try once there are real sentences that the files missed; Jarvis's history has them, on your PC only. It needs a free account at Google Colab or Kaggle, which only you can make, and about an afternoon. [Google's guide](https://ai.google.dev/gemma/docs/mobile-actions) uses the same form of examples.

## 5. What is not proven

Word, Excel, PowerPoint, Zoom, Teams, and Spotify, and what needs a Google account, were checked against the makers' lists of keys and with stand-ins, not in the real app (RISKS R122). [TESTLIST.md](../TESTLIST.md), part 8, has ten sentences for that.
