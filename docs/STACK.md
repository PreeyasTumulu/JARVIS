# The tech stack, part by part

What each part does, why it was chosen, what else there is, and how it can get better. How they work together is in [ARCHITECTURE.md](ARCHITECTURE.md), the decisions in [DECISIONS.md](DECISIONS.md).

Jarvis's own code is MIT. Some parts it fetches are not, and that matters to anyone who wants to sell something built on it: see the last column and [RISKS.md](RISKS.md#r124-parts-that-may-not-be-sold). Licences were read on 2027-01-02. This is no legal advice.

## The way of a sentence

```mermaid
flowchart LR
  YOU[You: voice, keys, phone] --> WAKE[Wake word]
  WAKE --> EARS[Ears: Whisper, and a second one]
  YOU -->|hold a key| EARS
  EARS --> RULES{Rules: five kinds, no AI}
  RULES -->|a rule fits| GUARD[Guard: repairs, no repeats]
  RULES -->|no rule fits| MODEL[Language model: Hermes 3 8B in Ollama]
  MODEL -->|picks a tool| GUARD
  MODEL -.->|only what is public| CLOUD[Cloud model]
  GUARD --> GATE{Safety gate: do, ask, never}
  GATE <-->|asks| YES[Your yes, for exactly this]
  GATE -->|runs| TOOLS[154 tools, and tools over MCP]
  TOOLS --> APPS[Windows and apps]
  TOOLS --> BROWSER[Your browser]
  TOOLS --> FILES[Files in allowed folders]
  TOOLS --> WEB[Search and data]
  TOOLS -->|encrypted| PHONE[Android phone]
  TOOLS -->|what came of it| ANSWER[Answer: notch, chat, voice]
  TOOLS -->|the result, when the model asked| MODEL
  MODEL --> ANSWER
  CLAUDE[Claude Code asks] --> ANSWER
  GATE --> LOG[(Log, history, memories on your disk)]
```

## Hearing

| Part | What it does | Why this one | Instead | How it gets better | Licence | In a product |
|---|---|---|---|---|---|---|
| **openWakeWord** | Listens for "Hey Jarvis" all day, on the processor, without storing anything. | Runs on any PC, free, and can be taught your voice. | Porcupine (paid for products), microWakeWord (for small chips) | Train an own word with voices that may be used. A product needs a new name anyway, so this is one step. | Code Apache-2.0, the ready-made "Hey Jarvis" model CC BY-NC-SA 4.0 | **replace it first** |
| **faster-whisper, small.en** | Turns what you say into text, with your names and words as hints. | It can be told who you know. About 135 ms a command on a 4 GB graphics card. | Parakeet, Canary (quicker, lost when others talk), whole cloud services | Learn from your corrections, which Jarvis already keeps. | MIT | yes |
| **Cohere Transcribe 2.0 Nano with onnx-asr** | A second ear for English (Phase 64), asked first on a PC without a graphics card. | 93 of 100 commands right together, 87 with Whisper alone. | Five models were compared: docs/benchmarks/ears.md | Hindi is missing from it, so it rests while Hindi is on. | Model Apache-2.0, package MIT | yes |
| **Silero VAD** | Notices when you begin and stop speaking. | Tiny and reliable; comes with faster-whisper. | WebRTC VAD (older, more mistakes in noise) | Wait a little longer in the middle of a sentence than at its end. | MIT | yes |

## Thinking

| Part | What it does | Why this one | Instead | How it gets better | Licence | In a product |
|---|---|---|---|---|---|---|
| **The rules (own code, rapidfuzz)** | Know 300 of the 481 everyday sentences in our test list, and turn them into an action at once. | A rule takes under 10 ms, does the same thing every time, and needs no graphics card. | Sending everything to a model, like most assistants | One file per app in config/apps, so others can add apps without programming. | MIT | yes |
| **Hermes 3 8B** | Understands what no rule knows, picks tools, and writes answers. | It chose tools best among the models tried for this laptop: 133 of 153 right. | Qwen 3.5 4B, Granite 4.1 3B, and six more are being compared | A model that fits the graphics card whole would answer much faster. Fine-tuning on Jarvis's own commands comes after that. | Llama 3 community licence: a product has to say "Built with Llama" | look at the terms |
| **Ollama** | Loads and runs the language model on your PC. | One installer, works with every card, speaks the same language as cloud services. | llama.cpp directly (less to install, more to maintain), vLLM (servers only) | For a product, ship llama.cpp inside, so there is one install and not two. | MIT | yes |
| **LangGraph** | Carries one request through its steps: think, check, ask, do, look at the result. | Every step is a visible place where it can stop, ask you, and go on. | Own loop (what Jarvis had before), CrewAI, AutoGen | It takes 2.5 s to load at the start. An own small loop would save that and one big dependency. | MIT | yes |
| **Groq and OpenRouter** | Free cloud models for hard public questions. Off when you have no key. | Free, and the privacy guard sends them nothing of yours. | Paid models from Anthropic, OpenAI, Google | Customers bring their own key. | Service terms; free tiers are for trying out | look at the terms |

## Doing

| Part | What it does | Why this one | Instead | How it gets better | Licence | In a product |
|---|---|---|---|---|---|---|
| **The safety gate (own code)** | Decides for each action: do it, ask first, or never. | It is code. No sentence on a web page and no model can talk it out of a rule. | A prompt that asks the model to be careful | A page where an office sets its own rules, and a log it can hand to an auditor. An office would most likely pay for this part. | MIT | yes |
| **UI Automation with comtypes** | Finds and presses buttons by name, types, reads windows. | Part of Windows, and exact: it sees the button, not pixels. | Screenshots with a vision model (slow, needs a big card) | A small screen model for apps that hide their buttons. | MIT | yes |
| **Playwright** | Works in your own browser: search, tabs, YouTube, Gmail, Calendar. | Uses the browser you are signed in to, so no passwords are needed. | Google's APIs (need an account review for a product) | For a product, official Gmail and Calendar access is steadier than reading pages. | Apache-2.0 | yes |
| **pywinrt** | Notifications, media keys, text in pictures, Bluetooth, camera. | The official Windows functions, from Python. | Older Win32 functions | Nothing urgent. | MIT | yes |
| **Search and data: Keenable, DuckDuckGo, Open-Meteo, yfinance** | Web search, weather, prices, currency. | Free and without a key. | Tavily, Exa, Brave Search (free up to a limit, then paid) | For a product: a paid search key, and a market data service with a licence, or leave markets out. | Keenable: personal use. yfinance: personal use, says its own page | **replace it first** |
| **MCP** | Lets Jarvis use other people's tools, and lets Claude use Jarvis's. | The common standard for this. | Own plug-ins for each app | A shelf of tried servers to switch on with one click. | MIT | yes |

## Answering and remembering

| Part | What it does | Why this one | Instead | How it gets better | Licence | In a product |
|---|---|---|---|---|---|---|
| **Piper** | Speaks the answers, on the processor. | Quick without a graphics card, and pleasant to listen to. | Kokoro 82M (Apache-2.0, knows Hindi too), the voices of Windows | Kokoro, or the public domain voices "cori" and "norman", with the speaking part as a program of its own. | GPL-3.0, and the default voice "alan" is not licensed for commercial use | **replace it first** |
| **The notch (own code, Direct3D 11, Pillow)** | The dark shape at the top of the screen with the orb. | It moves smoothly at 60 pictures a second and takes 3% of one processor core. | Electron, Tauri, WinUI | A typeface that also shows Hindi and Telugu: the look chooser. | MIT | yes |
| **FastAPI and Uvicorn** | The chat window, the setup page, and the link to the phone. | Small, quick, and checks every message's shape. | Flask, a desktop toolkit | Nothing urgent. | MIT and BSD | yes |
| **SQLite and ChromaDB** | History, contacts, timers, the audit log; memories found by meaning. | Files on your disk, no server. | sqlite-vec would replace ChromaDB with one small file | Replace ChromaDB with sqlite-vec: about a second less loading, and many packages fewer. | Public domain and Apache-2.0 | yes |

## On the phone, and around it

| Part | What it does | Why this one | Instead | How it gets better | Licence | In a product |
|---|---|---|---|---|---|---|
| **Kotlin, without a framework** | The Android app: taps and types for you, with the same safety rules. | One small app that starts at once on Android 8 to 17. | Flutter, React Native (cannot do accessibility work without Kotlin anyway) | Use it on real phones; so far only emulators have run it. | MIT | yes |
| **Python 3.12, uv, pytest, ruff, mypy** | The language, its packages, and the checks. | Most speech and AI packages are made for Python first. | Rust or C# (faster start, far fewer AI packages) | Only the parts that must be quick at the start would gain from Rust. | PSF, MIT, Apache-2.0 | yes |
| **GitHub Actions and Inno Setup** | Test every change on real Windows and emulated phones, and build the installer. | Free for an open project. | MSIX and the Microsoft Store | A signature, so that Windows stops warning at the first start. | Inno Setup: free for an open project, with a commercial licence for products | look at the terms |
| **Graphics card files (NVIDIA cuBLAS and cuDNN)** | Let Whisper use the graphics card. | Several times as quick as the processor. | DirectML or Vulkan, which also work with AMD and Intel | Fetch them on the customer's PC instead of shipping them, as Jarvis does today. | NVIDIA's own licence | look at the terms |
