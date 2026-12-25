# The plan: Jarvis everywhere you work

Written on 2026-12-25 from your brief: take everything useful in Gizmo, give Jarvis the thinking orb, bring what ChatGPT's Skydive does to your own PC and phone, and finish it as an open-source project. This is the map. Details stay where they belong: design in [ARCHITECTURE.md](ARCHITECTURE.md), decisions in [DECISIONS.md](DECISIONS.md), phases in [ROADMAP.md](ROADMAP.md), weak spots in [RISKS.md](RISKS.md), sources in [RESEARCH.md](RESEARCH.md) section 7.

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

## 3. What Skydive does, and Jarvis's answer

Skydive launched on 14 December 2026 for ChatGPT on the Mac, and on Windows four days later, for paid Pro and Business Premium plans.

| Skydive | Jarvis now | Next |
|---|---|---|
| You talk or type and watch it work | The same: notch on the PC, orb and card on the phone | Start while you are still speaking (Phase 44) |
| Streams video of the screen to a cloud model | Reads named controls and text; the screen stays on your hardware | A small local vision model for apps that name nothing (Phase 42) |
| Tasks take about 2 minutes on its own benchmark | About 3 s a step on this laptop | Fewer model calls (Phases 42 and 44) |
| Moving the mouse takes over; Esc twice stops it | A key, a click, or moving the mouse stops it; on the phone a touch or volume down | |
| Pauses a few seconds before sending or deleting | Waits for your yes, with no time after which it goes ahead | |
| Points at things and draws on the screen | The orb travels to what it presses | "Show me how" without pressing (Phase 44) |
| Works across apps in one task | One app per task on the PC, all allowed apps on the phone | Tasks across apps (Phase 42) |
| No Android version | This is the gap the phone app fills | |

Jarvis copies none of its design, name, or code. The ability is common to many projects; the look here is Jarvis's own.

## 4. Gizmo, feature by feature

Compared with Gizmo 1.2.2. Gizmo is GPL-3.0 and builds on Nectar and Bloom, and Jarvis is MIT, so features are written fresh for Jarvis and no code is taken ([ADR-114](DECISIONS.md)).

| Gizmo | Jarvis | Where |
|---|---|---|
| Notch with live words, state, result | done | Phase 36 |
| Dot sphere and loading animation | done, as the orb with its own shapes | Phase 36 |
| Timer bubble | done; pause and cancel by voice | Phase 36 |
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
| Music in the notch, with lyrics | planned | Phase 41 |
| Download, copy, and install progress | planned | Phase 41 |
| Drop files on the notch | planned | Phase 41 |
| Calendar in the notch | planned | Phase 41 |
| Bluetooth, Wi-Fi, microphone switch, camera photo | planned | Phase 41 |
| Browser tabs, YouTube "play the second one" | planned | Phase 42 |
| Styles, seven languages | later, if people ask | |
| A dock that replaces the taskbar | not planned: it is a different product, and Gizmo does it well | |

You can also run both: Gizmo's notch accepts status from other programs through its documented local API.

## 5. How it fits together

```mermaid
flowchart TB
  subgraph PC[Your PC]
    V[Voice, chat, tray] --> A[Agent graph]
    A --> G[Policy gate]
    G --> T[97 tools]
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
  PH <-. Phase 43: paired link .-> PC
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
| now | **Your hands-on checks** (section 8) | S | the notch, `operate_app`, and the phone app have each done three real tasks |
| 41 | The notch, complete: music with lyrics, download progress, file drop, today's calendar, modes, quick switches | M | every "planned, Phase 41" row above works, and an idle notch uses no measurable processor time |
| 42 | Better eyes: a small vision model when controls have no names, tasks across apps, a 30-task benchmark | L | 20 of 30 tasks finish without help, and no private screen leaves the PC |
| 43 | Phone and PC, linked: pair with a QR code, the phone uses the PC's model and memory, "open this on my PC" | L | the phone works away from home over your own encrypted link, with Ollama closed to the network again |
| 44 | Feels live: act while you speak, spoken Yes and No on the phone, "show me how", "Hey Jarvis" on the phone | M | the first visible reaction comes within one second of the end of your sentence |
| 45 | Offline on the phone: Gemma 4 E2B with LiteRT-LM | M | "open YouTube and play lofi" works in airplane mode, up to the point where YouTube needs the internet |
| 46 | Release 2.0: signed builds, demo video, site, first contributors | M | a stranger installs it from the README in 15 minutes |

**Order:** 41 is what you will see every day. 42 decides whether Jarvis can really do "everything I ask". 43 should come before you use the phone app outside your home, because Ollama has no password.

## 7. Projects to build on

Licences checked on 2026-12-25 in package metadata or on the project's page.

| Project | Licence | Use in Jarvis |
|---|---|---|
| [Mobilerun](https://github.com/droidrun/mobilerun) (was DroidRun) | MIT | reference for phone control; its benchmark tasks for Phase 42 |
| [mobile-use](https://github.com/minitap-ai/mobile-use) | Apache-2.0 | reference: planner and checker split; it reports finishing all of AndroidWorld |
| [Panda (blurr)](https://github.com/Ayush0Chaudhary/blurr) | MIT, by a third-party listing: check the file first | reference for a phone app with triggers |
| [AndroidWorld](https://github.com/google-research/android_world) | Apache-2.0 | 116 repeatable phone tasks for Phase 42 |
| [Holo 3.1 4B](https://huggingface.co/Hcompany/Holo-3.1-4B) | Apache-2.0 | first candidate for the vision step |
| [GUI-Owl 1.5 4B](https://huggingface.co/mPLUG/GUI-Owl-1.5-4B-Instruct) | MIT | second candidate, trained on phones and PCs |
| [Fara 1.5 4B](https://huggingface.co/microsoft/Fara1.5-4B) | MIT | browser tasks only |
| [browser-use](https://github.com/browser-use/browser-use) | MIT | reference for multi-step browser work |
| [Windows-MCP](https://github.com/CursorTouch/Windows-MCP) | MIT | compare its control reading with ours |
| [LiteRT-LM](https://developers.google.com/edge/litert-lm/overview) and Gemma 4 E2B | Apache-2.0 (Gemma 4) | Phase 45 |
| [openWakeWord](https://github.com/dscripka/openWakeWord) | Apache-2.0 | already used; "Hey Jarvis" on the phone |
| [Pipecat](https://github.com/pipecat-ai/pipecat) | BSD-2-Clause | ideas for interruptions in Phase 44 |
| [uiautomator2](https://github.com/openatx/uiautomator2) | MIT | automated tests of the phone app |
| [Gizmo](https://github.com/RudraSomaiya/gizmo) | GPL-3.0 | features only, no code; optional companion through its local API |
| [Operit](https://github.com/AAswordman/Operit) | its own GPL-style terms | ideas only |

## 8. What only you can do

In this order. Each takes minutes.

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
| Where the phone app thinks until Phase 43 | your PC over Tailscale | private, free, and works away from home |
| The name in public | think about it before 2.0 | many projects are called Jarvis, and the character belongs to Marvel. A name of your own is easier to find and to keep |

## 10. What could go wrong

| Risk | Likely | What we do |
|---|---|---|
| Hermes 3 8B is not good enough at multi-step tasks | yes | measure first (Phase 42), then a model trained for screens; the task log shows what really happened |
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
| "Good first issue" list | the Phase 41 rows are the right size |
