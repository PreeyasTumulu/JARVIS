# Jarvis

[![CI](https://github.com/PreeyasTumulu/JARVIS/actions/workflows/ci.yml/badge.svg)](https://github.com/PreeyasTumulu/JARVIS/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue)
![Windows 11](https://img.shields.io/badge/windows-11-0078D4)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

**A local-first voice assistant for Windows 11 that actually operates your laptop, and never acts without your yes.**

![Jarvis's chat: typing "send the clipboard to my phone", a confirmation, the reply, then a spoken timer](docs/demo.gif)

Say "Hey Jarvis" (or type), and a local LLM plans the request, calls typed tools to do it, and answers out loud. It opens apps, types and clicks in them, takes dictation into any app, controls your music, searches sites in your browser, reads your WhatsApp notifications and your email, tells you what's on your calendar, sends messages and email replies, places calls through your phone, answers data questions from free APIs, and remembers what you tell it. It can also answer Claude Code's questions for you by voice. Everything runs on your laptop by default; a free cloud model helps with hard public questions, and nothing private is ever sent to it.

> **New in v1.46.0:** the notch, complete. Music, downloads, and your next appointment beside it, files dropped on it, "take a photo", and a phone that helps itself in airplane mode. Since v1.45.0 your phone, linked. Scan a code, and the phone asks your PC's model and memory, also away from home. Since v1.44.0 an installer. One file, no terminal, and a first start that picks the models for your PC. Since v1.43.0 several things at once. Longer tasks go on in the background, you can talk while Jarvis talks, one request can go across several apps, and "show me how" points instead of pressing. Since v1.42.0 a first hello and light around the screen, since v1.41.0 Hindi and Hinglish. "Notepad kholo", "volume thoda kam karo", "Ravi ko message bhejo ki main late hoon", typed or spoken. Since v1.40.0 your voice. Read five sentences, and without a key Jarvis listens only to you; a spoken yes has to be yours too. Since v1.39.0 Indian names. Jarvis listens for the people in your WhatsApp and your contacts, matches names by sound, asks "Did you mean Karthik?" when it is not sure, and remembers your answer. Since v1.38.0 the Claude app by voice. "Go to chat mode", "open the second pinned chat", "turn on Remote Control", and "type", which uses Claude's own microphone. Since v1.37.0 the notch works with you. The orb flies out to what Jarvis presses, the steps of a task show as they happen, one button takes all of it back, and what cannot be undone has to be held for a second. Since v1.36.0 the living notch. It falls out of the edge of the screen like a drop, timers split off and flow back, and the dots of the orb form a picture of what Jarvis is doing. Since v1.35.0 everyday work. "Move the PDFs in Downloads to Bills", "what is the total by category", "email Ravi that I'll be late", "schedule a meeting tomorrow at 4", each with a yes before anything is sent or moved. Since v1.34.0 it sees what it did. "In Settings, turn on night light", "right click ...", "drag ... to ...", and "I clicked it, but I see no change" instead of a wrong "Done". Since v1.33.0 it knows what you mean. "Again", "a bit more", "undo that", "the second one", "no, in Chrome", "continue", and one short question instead of a guess. Since v1.32.0 your browser, properly: "Open YouTube" is a tab in the browser you use. "Search for lofi beats", "play the second video", "go back 30 seconds", "full screen", "go to the Gmail tab". And since v1.31.0 your apps: "open the chat with Ravi", dictate, "send it", and it goes out after your yes. See the [changelog](CHANGELOG.md).
>
> **Status:** Phases 0 to 51 are on `main`, tagged v1.38.0. Phases 0 to 32 are hand tested and logged in [docs/HANDTESTS.md](docs/HANDTESTS.md). Phases 44 to 51 passed [a short test by hand](docs/TESTLIST.md) on 2026-12-30. Phases 33 to 43 pass their tests, also on real Windows desktops in CI, but parts of them still need hands-on checks ([docs/RELEASING.md](docs/RELEASING.md)), and the Android app has not run on a phone yet. The chat window in the GIF above is the real interface: `jarvis ui` opens it, and `jarvis chat` works in a terminal. Phases 52 to 59 are on their branches until they are tested by hand. What comes next is in [docs/PLAN.md](docs/PLAN.md).

## What you can say

| | Examples |
|---|---|
| Apps and windows | "open VS Code" (and how long it took), "close Spotify in 20 minutes", "switch to WhatsApp", "close the calculator", "type hello world in Notepad", "click Save in Paint", "what does Notepad say", "what's on my screen" (OCR where apps show no text) |
| Inside an app or a page | "in Settings, turn on night light", "set the language to Hindi", "in Paint, make the canvas 800 by 600", "on this page, choose Express delivery", "the second Save", "right click ...", "double click ...", "drag ... to ..."; it says so when nothing changed |
| Without saying it all | "again", "a bit more", "too loud", "undo that", "open the second one", "close it", "no, the other file" (also while it works), "stop" and later "continue", "explain this" about the text you marked |
| From now on | "use Chrome for web pages", "use Spotify for music", "by editor I mean VS Code", "when I say work time, open Notepad"; "forget ..." ends it |
| Your apps by voice | "what's new on WhatsApp", "open the chat with Ravi", "reply I'll be there" (reads it back, sends after your yes), "open a new tab and search for flights to Goa", "scroll down", "click Reply", "open Claude, switch to my portfolio project, and start a new session", "learn my WhatsApp names" |
| Files and projects | "move the screenshots to a new folder called Shots", "rename ... to ...", "tidy up my Downloads folder" (each asks first), "undo that", "open my resume", "read the README in Downloads", "open this file in VS Code", "show the logs of the postgres container" |
| Notes and sheets | "note that the plumber comes on Tuesday", "what did I note yesterday", "open my notes", "add groceries and 450 to my budget sheet" (asks first), "what is the total of Amount by category", "sort by price", "highlight the duplicates", "make a pie chart" (in Excel, never saved), "show 18 percent of 2400 in the calculator" |
| Web | "search YouTube for lofi music", "look up Alan Turing on Wikipedia", "search the web for the latest Python release", "summarize https://..." |
| Data | "what's the weather tomorrow in Bangalore", "price of Reliance shares", "bitcoin in rupees", "convert 100 dollars to rupees" |
| A task in an app | "in Paint, make the canvas 800 by 600", "turn on night light in Settings": Jarvis works step by step while you watch; touch the mouse and it stops |
| Windows and power | "put Chrome on the left half", "show me the desktop", "switch to dark mode", "how much battery do I have", "keep the PC awake for two hours", "restart the computer" (asks first) |
| Modes | "start study mode" (apps, volume, brightness, theme, and focus together), "I'm done studying" |
| Selected text | "make this more formal", "translate this to Hindi" (shows you the new text and pastes it over the old after your yes) |
| Media | "play lofi beats on spotify", "pause the music", "next song", "resume", "what's playing" (instant, no model needed), in Spotify, YouTube, or any player |
| Developer | "what changed in my shop repo", "commit it" (drafts the message, asks first), "push it" (asks first), "start the shop project" (compose, waits until ready), "run redis on port 6379", "connect to my pi" (opens a terminal) |
| In Hindi or Hinglish | "chrome kholo", "gaana roko", "paanch minute ka timer lagao", "kal subah saat baje yaad dilana", "priya ko message bhejo ki main pahunch gaya"; say "understand Hindi" once for the microphone |
| Hands-free, and only for you | "learn my voice" and five sentences; then "start listening" once, then "open calculator", "ten plus ten", "play the song", with no key and no name; talk between people is left alone and forgotten. "Open Claude", "type", dictate, "improve my prompt" |
| Dictation | hold `Ctrl+Alt+D` and speak, or tap it and keep your hands free: the text appears where your cursor is, in any app ("new line", "comma", "scratch that" work, and it learns your own words) |
| Meetings | press `Ctrl+Alt+N` or say "take notes": both sides of a call become a summary, action items, and a transcript, all on your laptop. Then "what were the action items", "what did they say about the budget" |
| System | "set the volume to 30", "dim the screen", "lock my computer", "take a screenshot", "take a photo" (asks first), "turn off Bluetooth", "mute my microphone", "set a timer for 10 minutes", "remind me to call the bank at 5" |
| People | "message Mom that I'll be late", "call Mom", "read my notifications", "anything new from Ravi" |
| Your phone | "find my phone" (rings it, even on silent), "send this file to my phone", "send the clipboard to my phone", "remind me on my phone at 7" (free, over your Wi-Fi with KDE Connect, or an ntfy push away from home) |
| Mail and calendar | "email Ravi that I'll be late", "schedule a meeting tomorrow at 4", "move the dentist to Friday at 5" (filled in on Gmail's or Google Calendar's own page, read out, and sent or saved after your yes), "any new email", "read the one from Ravi", "reply that I'll send it tonight", "what's on today", "my next meeting", "am I free on Friday" |
| Focus and clipboard | "start a focus session for 50 minutes", "end my focus session", "what did I copy earlier", "put the second last thing I copied back on the clipboard" (clipboard history is off until you turn it on) |
| Memory | "remember that my manager is Ravi", "who is my boss", "what did I ask about Docker last week", "when did I check the weather", "forget what I asked about my doctor" |
| Briefing and news | "good morning" or "brief me": weather, today's calendar and reminders, unread email and messages, and how many AI stories there are; "what's new in AI" (saved with links) |
| The screen | "what's on my screen", "what does this error mean" (a local vision model; the screenshot never leaves the laptop) |
| Thinking | "think harder: why did the Roman empire fall in the west but not in the east" (a free cloud model) |
| GitHub (and any MCP server) | "any open issues on JARVIS", "read issue 12", "open an issue titled ..." (asks first), "find repos about wake words" |
| The Claude app | "open Claude", "go to chat mode", "open the second pinned chat", "switch to new tab", "type" (Claude's own microphone) ... "send it", "turn on Remote Control" (asks first) |
| Claude Code | Claude asks "Which database? one, PostgreSQL. two, SQLite." and you say "two" |

## The notch and the orb

A small panel at the top of the screen shows what Jarvis hears, does, and asks. It moves like a liquid: it drops out of the edge of the screen, opens, and is swallowed again. Timers, the notetaker, the song that plays, downloads, and your next appointment hang beside it in drops of their own. Carry a file to it, and it opens to take it. The orb tells you the state before you read a word: a sphere while it listens, three orbits while it thinks, one ring while it waits for your yes, and a picture of the task while it works ([how it is made](docs/ORB.md)). When Jarvis works in an app, the orb flies to what it is about to press, and the notch lists the steps. A Yes that cannot be undone has to be held.

![The notch in eighteen states: listening, thinking, gathered around the orb, searching, sending, asking with Yes and No, the steps of a task with the orb there and with the orb out, a red button that says Hold to delete and is half full, All four done with an Undo button, speaking, an error, with timers and the notetaker beside it, taking a dropped file and asking what to do with it, and with a download, a song, an appointment, and a microphone that is off](docs/notch.png)

`uv run jarvis notch demo` plays every state without a running Jarvis.

## On your phone

[`android/`](android/README.md) is a first preview of Jarvis for Android: tap the orb, say "open YouTube and play lofi beats", and watch it happen. It thinks on your own PC or a server you choose, stays out of banking and password apps, and shows you a message before it is sent. With no network it still opens apps and sets timers, and a small model of its own answers what it can.

## What it could look like

The chosen direction: the orb and the edge glow around a chat ([ui-demos/chat.html](ui-demos/chat.html), in light and dark):

![Chat: the orb in the header, the screen edge glowing, and a confirmation in the conversation](ui-demos/screenshots/chat-confirm.jpg)

It came out of six concepts, each one standalone page you can open by double-click ([ui-demos/](ui-demos/README.md)):

| Reactor | Orb | Edge glow |
|---|---|---|
| ![Reactor](ui-demos/screenshots/reactor-listening.jpg) | ![Orb](ui-demos/screenshots/orb-listening.jpg) | ![Edge glow](ui-demos/screenshots/edge-confirm.jpg) |
| **Terminal** | **Pill** | **Constellation** |
| ![Terminal](ui-demos/screenshots/terminal-speaking.jpg) | ![Pill](ui-demos/screenshots/pill-confirm.jpg) | ![Constellation](ui-demos/screenshots/constellation-confirm.jpg) |

## Why it is different

- **Safety in code, not in a prompt.** Every tool has a risk floor. Sending, deleting, stopping, calling, or buying waits for your explicit yes, and the approval is bound to the exact action Jarvis showed you. Config can tighten a rule, never loosen it.
- **Private stays local.** Messages, notifications, files, the clipboard, screen text, contacts, and memories are labelled private, and the router raises an error rather than send them to a cloud model. Tests prove it with a fake cloud that records everything.
- **Six looks to choose from.** [ui-demos/](ui-demos/README.md) has six standalone concepts for the new interface, each showing listening, thinking, speaking, waiting for your yes, running a tool, and errors. Double-click one to try it.
- **Content is data.** Text from web pages, files, notifications, and windows is wrapped as untrusted and can never approve anything. Secret-looking values are hidden before the model sees them.
- **Everything is audited.** Every tool call, its arguments, the decision, and the result go to a local SQLite log (`jarvis audit`).
- **Honest about Windows.** What is unreliable is written down in [RISKS.md](docs/RISKS.md), with the workaround.

## Claude Code, by voice

When Claude Code needs you, Jarvis says the question and the options aloud, shows them on its page, and passes your answer back, so you can step away from the terminal. Permission prompts work the same way with a clear "yes" or "no", and Jarvis tells you when Claude is waiting or done. If you are away from the PC, the question can follow you to your phone (an ntfy push with answer buttons, or a Twilio call). No model is involved in matching your answer.

```powershell
uv run jarvis claude-hook test       # try it
uv run jarvis claude-hook install    # turn it on for Claude Code
```

Jarvis is also an MCP server: Claude Code or Claude Desktop can call some of its tools (weather, sums, currency, prices, web search by default) through `jarvis mcp serve`. Only public tools can be offered, every call passes Jarvis's policy gate and audit log, and anything that needs a yes is asked on Jarvis's own voice and terminal ([setup](docs/SETUP.md)).

## How it works

```mermaid
flowchart LR
  V[Voice: Hey Jarvis or push-to-talk] --> STT[faster-whisper]
  STT --> A[Agent core]
  T[Text: jarvis chat or the local API] --> A
  A <--> M[Router: Hermes 3 8B local, free cloud for public questions]
  A --> P[Policy gate: safe, confirm, blocked]
  P --> R[92 typed tools + MCP servers]
  R --> W[Apps, UI, files, web, Brave, data, WhatsApp, calls, notifications, system]
  R <--> O[operate_app: look, plan, carry it out]
  A --> E[Events: notch, tray, voice, local API, audit log]
  C[Claude Code hooks] --> B[Bridge] --> E
```

The full design is in [ARCHITECTURE.md](docs/ARCHITECTURE.md), and every tradeoff is in [DECISIONS.md](docs/DECISIONS.md).

## Quick start

**Just look first:** double-click `ui-demos/chat.html` (or any page in `ui-demos/`). It runs offline in your browser, with nothing to install.

**Install Jarvis** (from v1.44.0 on): get `JarvisSetup-<version>.exe` from the [releases](https://github.com/PreeyasTumulu/JARVIS/releases) and open it. It needs Windows 11 and no administrator. Afterwards a page shows which models fit your PC and fetches them after your click. The file is not signed yet, so Windows warns: **More info**, then **Run anyway**.

**Run it from the source:** it needs Windows 11, [uv](https://docs.astral.sh/uv/), and [Ollama](https://ollama.com). A GPU with 4 GB is enough. Full details are in [SETUP.md](docs/SETUP.md).

```powershell
git clone https://github.com/PreeyasTumulu/JARVIS.git
cd JARVIS
powershell -ExecutionPolicy Bypass -File .\install.ps1     # checks, installs, downloads; -DryRun to only look
uv run jarvis serve --wake
uv run jarvis ui                 # the chat window
```

The installer asks before installing uv or Ollama with winget, uses the GPU for speech recognition when it finds an NVIDIA card, and never overwrites your `config/local.toml` or `.env`. The manual steps are in [SETUP.md](docs/SETUP.md).

Copy `.env.example` to `.env` only for the services you want (all optional: a free Groq key makes hard public questions better; the rest are listed there). Say "Hey Jarvis" (or hold or tap `Ctrl+Alt+J`) and try "open notepad" or "what's the weather". No voice? `uv run jarvis chat` types instead. Hold `Ctrl+Alt+D` to dictate into the app you are typing in. `Ctrl+Alt+X` or "stop" cancels. `uv run jarvis startup enable` starts it at every login in the tray. Add contacts with `uv run jarvis contacts add "Amma" "+91 98765 43210" --alias Mom`.

## Tech stack

| Area | Choice |
|---|---|
| Language | Python 3.12 with uv |
| Local model | Nous Hermes 3 8B on Ollama, native tool calling; any OpenAI-compatible model by config |
| Cloud (optional, public questions only) | Groq gpt-oss-120b, then OpenRouter's free Nemotron, both free tiers |
| Voice | openWakeWord ("hey jarvis"), Silero VAD, faster-whisper on the GPU, Piper or Windows SAPI |
| Automation | Windows UI Automation (comtypes), SendInput, Playwright driving your default browser (Brave, Chrome, or Edge) |
| Interface | the notch (Direct3D 11 through ctypes on a Win32 layered window, with Pillow as a fallback), the chat window (served by Jarvis, shown in Brave's app mode), a rich CLI, a pystray tray icon, and a local FastAPI and WebSocket API |
| Phone | Kotlin with Android's accessibility service, ZXing for the code, LiteRT-LM for the phone's own model |
| Storage | SQLite (local audit log, history, contacts, memories) |

## Quality

About 3,500 tests run in CI on Windows, and 34 for the phone app's core. They include 60 end-to-end scenarios that drive the whole pipeline with Windows and the network faked, and the same scenarios run against the real local model with `pytest -m llm`. Two more workflows leave the fakes behind: one starts the real Jarvis on a real Windows desktop with a virtual sound cable, presses its keys, talks to it, and reads what lands in Notepad and in the notes, and one asks the real Hermes 3 8B, which picks the right first tool for 92% of 131 commands ([benchmark](docs/benchmarks/phase40.md)). CI also checks that the repository holds no em dashes and no personal data: home folder paths, home network addresses, real-looking phone numbers, real email addresses, or API keys (`scripts/check_personal.py`).

## Documentation

| Document | Contents |
|---|---|
| [Plan](docs/PLAN.md) | Where Jarvis is going: the notch, Skydive-style control, the phone, and the phases to 2.0 |
| [Android](android/README.md) | The phone app: setup, what it never does, how to build it |
| [Architecture](docs/ARCHITECTURE.md) | Components, agent loop, tool system, safety model, router, voice, the bridge, storage |
| [Setup](docs/SETUP.md) | Install, keys, Windows settings, Brave, the Claude Code bridge, phone, calls |
| [Troubleshooting](docs/TROUBLESHOOTING.md) | "Hey Jarvis" does not wake it, and everything else |
| [Roadmap](docs/ROADMAP.md) | The nine phases, their tests, and what comes after 1.0 |
| [Decisions](docs/DECISIONS.md) | Every design decision, and the ones still open |
| [Risks](docs/RISKS.md) | Windows reliability, privacy, accounts |
| [Research](docs/RESEARCH.md) | Similar projects, phone calls, small models, feature ideas |
| [Demo](docs/DEMO.md) | A five-minute demo script |
| [Contributing](CONTRIBUTING.md), [Security](SECURITY.md) | How to help, how to report a problem |
| [Changelog](CHANGELOG.md) | Every version, phase by phase |

## License

[MIT](LICENSE). Piper TTS is GPL-3.0 and is used only as an optional extra, never bundled ([ADR-006](docs/DECISIONS.md#adr-006-mit-license-piper-as-an-optional-extra)).
