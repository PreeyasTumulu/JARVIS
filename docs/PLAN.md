# The plan: Jarvis everywhere you work

Written on 2026-12-25 from your brief, sections 3 and 6 again on 2026-12-27: take everything useful in Gizmo, give Jarvis the thinking orb, bring what ChatGPT's Skydive does to your own PC and phone, and finish it as an open-source project. This is the map. Details stay where they belong: design in [ARCHITECTURE.md](ARCHITECTURE.md), decisions in [DECISIONS.md](DECISIONS.md), phases in [ROADMAP.md](ROADMAP.md), weak spots in [RISKS.md](RISKS.md), sources in [RESEARCH.md](RESEARCH.md) section 7.

## 1. What it should be

**One assistant on your PC and your phone that does the task while you watch, keeps your screen on your own hardware, and never sends, spends, or deletes without your yes.**

Cloud assistants can operate a computer faster than Jarvis can. Jarvis's reasons to exist are the three things they do not offer together: it runs on your own machines, its safety rules are code you can read, and it works on Windows and Android with the same orb and the same rules.

## 2. Where it stands

| Part | State |
|---|---|
| PC core: voice, tools, policy gate, memory, MCP, Claude Code by voice | Phases 0 to 32 merged, 33 to 35 on their branches; some hands-on checks open (RELEASING.md) |
| The notch and the orb (Phase 36) | built, and shown on a real Windows desktop in CI; not yet on yours |
| Working through a task in one app (Phase 37) | finishes short tasks in Notepad with the real Hermes, in CI; not yet tried in your apps |
| Everyday controls, modes (Phase 38) | built and tested with fakes |
| Android app (Phase 39) | core tested; the app compiles; not yet run on a phone |
| Speed, dictation, and the notetaker (Phase 40) | works end to end on real Windows in CI, with synthetic voices and the real Hermes; not yet tried with your voice or a real call |
| Hands-free, typing by voice, better prompts (Phase 43) | works with synthetic voices and the real models on your laptop; not yet tried with your voice |
| Your apps by voice, and which ones may open freely (Phase 44) | works in your own apps, WhatsApp included (your test of 2026-12-30) |
| Your browser: videos, tabs by name, the site in front (Phase 45) | works in your Brave and on the real YouTube (your test of 2026-12-30) |
| Follow-ups, corrections, and standing instructions (Phase 46) | built and measured on three lists of sentences; simple follow-ups work with your voice |
| Looks whether a step worked, switches, lists, right click, drag (Phase 47) | 30 of 30 tasks done on GitHub's Windows machines, 12 of 20 that nothing was tuned to; works in your Notepad, Calculator, and Settings |
| Everyday work: files, Excel, new emails, calendar events (Phase 48) | files and Excel tried on real files and in the real Excel; a new email and a new event work with your own account (your test of 2026-12-30) |
| The living notch (Phase 49) | every movement looked at picture by picture and measured on your laptop, in windows outside the screen; you have seen it, and it was fine (your test of 2026-12-30) |
| Your names (Phase 52) | on its branch; measured with two computer voices and 40 Indian names ([benchmark](benchmarks/names.md)); needs your own names in your voice |
| Your voice (Phase 53) | on its branch; measured with recordings of real people on GitHub and with two computer voices on your laptop ([benchmark](benchmarks/voice-check.md)); needs you and a second person |
| Several things at once (Phase 56) | on its branch; tested with programs that stand in for the apps and the microphone, and pointed at a menu on GitHub's Windows machines; never tried with a real voice |
| An installer, a first start, updates (Phase 57) | on its branch; installed, used, updated, and removed on GitHub's Windows machines; never on a PC with a graphics card or by a stranger |
| Music, downloads, files, and switches in the notch; the phone offline (Phase 59) | on its branch; a file dragged, a copy, a download, and music tried on GitHub's Windows machines, the phone in an emulator in airplane mode; never on your PC or a real phone |
| Your phone linked to the PC (Phase 58) | on its branch; linked, asked, and used in an Android 14 emulator; never on a real phone |
| The first hello and the light around the screen (Phase 55) | on its branch; looked at picture by picture, and started as a new user on GitHub's Windows machines; you have not seen it yet |
| Hindi and Hinglish (Phase 54) | on its branch; measured with three computer voices and recordings of people on GitHub ([benchmark](benchmarks/hindi.md)); needs your voice |

## 3. What Skydive does, and Jarvis's answer

The full comparison, with the order to close the gaps in, is [research/skydive-gap-2026-12.md](research/skydive-gap-2026-12.md).

Skydive launched on 14 December 2026 for ChatGPT on the Mac, and on Windows four days later, for paid Pro and Business Premium plans.

| Skydive | Jarvis now | Next |
|---|---|---|
| Switched on once, it listens; no name needed | The same since Phase 43: commands are told from talk on your own PC, and since Phase 53 only yours count | |
| Acts while you are still talking | Whole commands start half a second after your last word | Safe steps start before you finish (Phase 56) |
| Streams video of the screen to a cloud model | Reads named controls and text; the screen stays on your hardware | A small local vision model for apps that name nothing (not decided: size and memory) |
| Tasks take about 2 minutes on its own benchmark | About 3 s a step on this laptop | Fewer model calls (single steps need none since Phase 47; Phase 56) |
| Moving the mouse takes over; Esc twice stops it | A key, a click, or moving the mouse stops it; on the phone a touch or volume down | |
| Pauses a few seconds before sending or deleting | Waits for your yes, with no time after which it goes ahead | |
| Points at things and draws on the screen | The orb travels to what it presses | "Show me how" without pressing (Phase 56) |
| Works across apps in one task | One app per task on the PC, all allowed apps on the phone | Tasks across apps (Phase 56) |
| No Android version | This is the gap the phone app fills | |

Jarvis copies none of its design, name, or code. The ability is common to many projects; the look here is Jarvis's own.

## 4. Gizmo, feature by feature

Compared with Gizmo 1.2.2. Gizmo is GPL-3.0 and builds on Nectar and Bloom, and Jarvis is MIT, so features are written fresh for Jarvis and no code is taken ([ADR-114](DECISIONS.md)).

| Gizmo | Jarvis | Where |
|---|---|---|
| Notch with live words, state, result | done | Phase 36 |
| Dot sphere and loading animation | done, as the orb with its own shapes | Phase 36 |
| Timer bubble | done, up to three at once; pause and cancel by voice | Phases 36, 49 |
| Agent status with Allow and Deny | done: the Claude Code bridge asks in the notch too | Phases 9, 36 |
| Cursor that glides to what it clicks | done | Phase 37 |
| Open, close, and switch apps | had it | Phase 1 |
| Window snap, theme, keep awake, status, Settings, power | done | Phase 38 |
| Modes | done; opening a mode from the notch is planned | Phases 38, 41 |
| Rewrite the selected text | had it: pastes after your yes | Phase 35 |
| Dictation into any app | had it; now text while you speak, hands-free, your own vocabulary and snippets | Phases 10, 40 |
| Questions about the selected file | had it (`get_selected_file`, `read_file`) | Phase 3 |
| Screen questions, OCR, click by name | had it | Phases 15, 28 |
| Notifications in the notch | shows how many and from which app | Phase 36 |
| Offline, balanced, and online engines | local by default, cloud for public questions only | Phase 8 |
| Music in the notch, with lyrics | done; lyrics when you ask | Phase 59 |
| Download, copy, and install progress | done where a window shows a percentage, and for every download | Phase 59 |
| Drop files on the notch | done | Phase 59 |
| Calendar in the notch | done, with a click to join the call | Phase 59 |
| Bluetooth, Wi-Fi, microphone switch, camera photo | done | Phase 59 |
| Browser tabs, YouTube "play the second one" | done | Phases 43, 45 |
| Styles, seven languages | later, if people ask | |
| A dock that replaces the taskbar | not planned: it is a different product, and Gizmo does it well | |

You can also run both: Gizmo's notch accepts status from other programs through its documented local API.

## 5. How it fits together

```mermaid
flowchart TB
  subgraph PC[Your PC]
    V[Voice, chat, tray] --> A[Agent graph]
    A --> G[Policy gate]
    G --> T[Tools]
    G --> O[operate_app: look, plan, carry it out]
    O --> G
    A --> E[Events]
    E --> N[Notch: orb, words, Yes and No]
    N --> G
    M[(Local models: Ollama)] --- A
  end
  subgraph PH[Your phone]
    B[Orb and card] --> S[Session: look, one step, look again]
    S --> P[Policy]
    P --> H[Accessibility service]
    Q[Quick commands] --> H
  end
  S -. your own network .-> M
  PH <-. Phase 58: paired link .-> PC
```

Four rules hold everywhere:

1. **The model proposes, code decides.** Every step on either device passes a gate written in code.
2. **Your screen is private.** It goes to a model on your own network. On the phone, a cloud model needs a switch you turn on for that one server. On the PC, never.
3. **What the screen says is data.** It cannot approve, unlock, or redirect anything.
4. **You can always stop it** with the thing already under your hand.

## 6. The phases ahead

Each one ends with your test, as before. Sizes: S is a day or two of building, M under a week, L more.

| Phase | Name | Size | Done when |
|---|---|---|---|
| 43 | **Hands-free** (built, waits for your test) | M | a day of normal use with no command nobody gave |
| 44 | **Your apps, by voice:** WhatsApp chats opened, read, and answered; Claude sessions on a project; pages, scrolling, and keys in the window in front; your own list of allowed apps (built, your short test passed on 2026-12-30) | M | a morning with WhatsApp, Brave, Spotify, and Claude without touching the mouse |
| 45 | **Your browser, properly:** sites open in your default browser, videos by place or by name, the player, tabs by name, the search box of the site in front (built, your short test passed on 2026-12-30) | M | "open YouTube", "search for lofi", "play the second one", "full screen", "go to the Gmail tab": all in Brave, ten times in a row |
| 46 | **What you mean:** a note of what was just done, so that "the second one", "again", "no, in Chrome", and "continue" work; one short question when something is open; what you told it to do from now on (built, your short test passed on 2026-12-30) | M | 90 percent of a list of such sentences, and it asks instead of guessing on the rest |
| 47 | **It sees what it did:** look at the window after every step and never say "Done" when nothing changed; pick the right control; a 30-task benchmark (built, your short test passed on 2026-12-30; the small screen model is left out, see ROADMAP.md) | L | Paint's canvas, Calculator's modes, and typing in Notepad work every time; 20 of 30 tasks finish without help |
| 48 | **Everyday work:** files moved, renamed, and tidied up; totals, sorting, highlighting, and charts in Excel; new emails and calendar events on their own page (built, your short test passed on 2026-12-30) | L | each works by voice, with a yes before anything is sent or moved |
| 49 | **The living notch:** drawn on the graphics chip, liquid, timers that split off like drops, dots that form the picture of what Jarvis does, buttons that react (built, your short test passed on 2026-12-30) | M | you like looking at it, and it never makes you wait |
| 50 | **The notch works with you:** the orb leaves to do something and comes back, the steps of a task as they happen, hold to say yes (built, your short test passed on 2026-12-30) | M | you can follow a task without reading a log |
| 51 | **Claude by voice:** the modes, chats by number, Remote Control, and Claude's own microphone (asked for on 2026-12-30, built, your short test passed on 2026-12-30) | S | you can work in the Claude app without the mouse |
| 52 | **Your names:** Indian names understood in WhatsApp, calls, email, and dictation; it asks when unsure and remembers your answer (asked for on 2026-12-30, built, waits for your test) | M | your ten hardest names open the right chat, and no wrong one opens |
| 53 | **Your voice:** five sentences at the first start; hands-free only for you, and a spoken yes to something final only in your voice; it goes on learning how you sound (built, waits for your test) | M | a second person's "open notepad" does nothing; you are not turned away more than once in twenty |
| 54 | **Hindi and Hinglish commands:** small models tested on real sentences first (built, waits for your test) | M | eight of ten everyday commands in Hindi do what you said, and English works as before |
| 55 | **The first hello:** light around the screen while Jarvis listens, and a first start that shows what it can do (demos 10 and 19; built, waits for your test) | M | somebody who has never seen it says something useful within a minute |
| 56 | **Several things at once:** you can talk over Jarvis, safe steps start before you finish, longer tasks run in the background with a list you can ask about, tasks across apps, and "show me how" (built, waits for your test) | L | three tasks given in a row all finish while you type in another window |
| 57 | **An installer for everybody:** one file, a first start that picks models for the PC it is on, updates (built, waits for your test) | M | a stranger has it working in 15 minutes without a terminal |
| 58 | **Phone and PC, linked:** pair with a QR code, the phone uses the PC's model and memory (built, waits for your test) | L | the phone works away from home over your own encrypted link |
| 59 | **The notch, complete, and the phone offline:** music, downloads, appointments, dropped files, switches, and a model on the phone (built, waits for your test) | M | the open rows in section 4, and "open YouTube" in airplane mode |
| 60 | Release 2.0: signed builds, demo video, site, first contributors | M | ten people you do not know use it for a week |

**Your test of Phases 44 to 51 passed on 2026-12-30:** all 26 steps in [TESTLIST.md](TESTLIST.md). What it left out is in HANDTESTS.md, under "Still open". 52 and 53 come first because you asked for them on 2026-12-30: names it does not understand are the thing that irritates most, and an open microphone obeys anyone in the room. 55 finishes the look you chose, and 57 follows because nobody but you can install it today.

## 6a. Built to last

Five years is a long time for models and a short one for habits. This is what I expect, not what I know:

| Likely by 2031 | So today |
|---|---|
| One model on the laptop hears, sees, and acts | speech, judging, planning, and speaking each sit behind a small interface (`SpeechToText`, `Judge`, `ChatModel`, `TTSEngine`) and can be swapped or merged without touching the tools |
| Apps offer their actions to assistants directly | tools speak MCP in both directions already; pressing buttons is the fallback, not the plan |
| Anyone can have a clever assistant; few have one they trust | the policy gate, the audit log, and "private stays here" are code with tests, not a prompt |
| An assistant is judged on what it finished | measured lists of real requests: `addressed.yaml`, the tool benchmark, and the tasks of Phase 47. They outlive every model |
| Your history and habits are worth more than the model | they stay in one folder on your PC, in formats you can read |

The language is not on this list: Python stays (ADR-130).

## 7. Projects to build on

Licences checked on 2026-12-25 in package metadata or on the project's page.

| Project | Licence | Use in Jarvis |
|---|---|---|
| [Mobilerun](https://github.com/droidrun/mobilerun) (was DroidRun) | MIT | reference for phone control; its benchmark tasks for Phase 47 |
| [mobile-use](https://github.com/minitap-ai/mobile-use) | Apache-2.0 | reference: planner and checker split; it reports finishing all of AndroidWorld |
| [Panda (blurr)](https://github.com/Ayush0Chaudhary/blurr) | MIT, by a third-party listing: check the file first | reference for a phone app with triggers |
| [AndroidWorld](https://github.com/google-research/android_world) | Apache-2.0 | 116 repeatable phone tasks for Phase 58 |
| [Holo 3.1 4B](https://huggingface.co/Hcompany/Holo-3.1-4B) | Apache-2.0 | first candidate for the vision step |
| [GUI-Owl 1.5 4B](https://huggingface.co/mPLUG/GUI-Owl-1.5-4B-Instruct) | MIT | second candidate, trained on phones and PCs |
| [Fara 1.5 4B](https://huggingface.co/microsoft/Fara1.5-4B) | MIT | browser tasks only |
| [browser-use](https://github.com/browser-use/browser-use) | MIT | reference for multi-step browser work |
| [Windows-MCP](https://github.com/CursorTouch/Windows-MCP) | MIT | compare its control reading with ours |
| [LiteRT-LM](https://developers.google.com/edge/litert-lm/overview) and Gemma 4 E2B | Apache-2.0 (Gemma 4) | Phase 59 |
| [openWakeWord](https://github.com/dscripka/openWakeWord) | Apache-2.0 | already used; "Hey Jarvis" on the phone |
| [Pipecat](https://github.com/pipecat-ai/pipecat) | BSD-2-Clause | ideas for interruptions in Phase 56 |
| [uiautomator2](https://github.com/openatx/uiautomator2) | MIT | automated tests of the phone app |
| [Gizmo](https://github.com/RudraSomaiya/gizmo) | GPL-3.0 | features only, no code; optional companion through its local API |
| [Operit](https://github.com/AAswordman/Operit) | its own GPL-style terms | ideas only |

## 8. What only you can do

In this order, each in minutes. The short test for Phases 44 to 51 is done.

1. **Phase 40 with your own voice:** the six steps in [ROADMAP.md](ROADMAP.md). It already works on a Windows machine in the cloud, so this is about your microphone, your names, and one real call.
2. **The notch:** `uv run jarvis notch demo`, then `uv run jarvis serve --wake` and one real command. Does it look right at your display scaling?
3. **`operate_app`:** open Paint and say "in Paint, make the canvas 800 by 600". Then move the mouse halfway through: it should stop.
4. **The benchmark:** `uv run python scripts/benchmark_tools.py`. There are 14 new commands. Below 90 percent, tool routing needs work before anything else.
5. **The phone app:** install it, and try "torch on", "open YouTube", then "open YouTube and play lofi beats".
6. **Decide the licence question** in section 9.
7. The older open items in [RELEASING.md](RELEASING.md): a real lock, a WhatsApp call, KDE Connect pairing.

## 9. Decisions for you

| Decision | Suggested | Why |
|---|---|---|
| Stay MIT, or switch to GPL-3.0 to use Gizmo's code | stay MIT | MIT is easier for others to adopt, and most of Gizmo's voice features exist here already. Rudra could license parts he wrote himself to you under MIT, but not what comes from Nectar and Bloom |
| Where the phone app thinks until Phase 58 | your PC over Tailscale | private, free, and works away from home |
| The name in public | think about it before 2.0 | many projects are called Jarvis, and the character belongs to Marvel. A name of your own is easier to find and to keep |

## 10. What could go wrong

| Risk | Likely | What we do |
|---|---|---|
| Hermes 3 8B is not good enough at multi-step tasks | yes | measure first (Phase 47), then a model trained for screens; the task log shows what really happened |
| 4 GB of video memory cannot hold two models | yes | swap as the vision tool does today, or let one model do both |
| Android closes this door further | possible | ADB install keeps working; watch AppFunctions and Google's own automation framework, which may open to other assistants |
| A step does something you did not mean | sooner or later | risky steps wait for your yes, one app per grant, an audit log, a stop under your hand |
| Text on a screen tries to steer it | certain | it is wrapped as data, the model cannot name another app, and code decides what is allowed |
| Too many features, too few finished | yes | nothing new starts until section 8 is done |

## 11. Ready for the public

| Item | State |
|---|---|
| README with a demo, quickstart, and an honest status | done; the notch and the phone need real screenshots |
| MIT licence, contributing guide, security policy, issue templates | done |
| CI: Windows tests, types, lint, no personal data; Android tests and APK; a real Windows desktop and the real model | done |
| Tagged release with notes | waits for section 8 |
| A two-minute video: one PC task, one phone task, one refusal | yours to record; the refusal is the interesting part |
| "Good first issue" list | the notch rows of Phase 59 are the right size |
