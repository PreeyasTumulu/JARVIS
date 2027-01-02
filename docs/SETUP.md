# Setup guide

This guide grows with each phase. Steps marked with a phase number are not needed until that phase.

## 1. Verified environment

Checked on 2026-10-14 on the development laptop.

| Item | Found | Notes |
|---|---|---|
| OS | Windows 11 Home, build 26300 | |
| CPU | AMD Ryzen 7 6800H (8 cores, 16 threads) | Fast enough for CPU speech-to-text |
| RAM | 15.3 GB | Tight with Docker Desktop and an 8B model, see RISKS.md |
| GPU | NVIDIA RTX 3050 Laptop, 4 GB VRAM, driver 566.07 | `hermes3:8b` (4.7 GB) will not fit fully, Ollama splits it with the CPU |
| Free disk | 38.5 GB on C: | Enough for models (about 8 GB total) |
| Python | 3.12.10 (Microsoft Store build) | Not used by Jarvis: the Store build sandboxes AppData writes. The project uses a uv-managed Python 3.12 instead (ADR-019) |
| uv | 0.11.11 | Manages the project's Python and dependencies |
| Microphones | AudioRelay "Virtual Mic" is the Windows default (silent); Realtek "Microphone Array" picks up sound | `config/local.toml` sets `input_device = "Microphone Array"` |
| Ollama | 0.40.4 | Hermes 3 not pulled yet |
| Ollama models already present | llama3.2:3b, gemma3:4b, qwen3-vl, nomic-embed-text, smollm2 | `nomic-embed-text` is useful later for tool retrieval |
| git | 2.53.0 | Configured as PreeyasTumulu |
| GitHub CLI (gh) | Not installed | Repository created on github.com instead |
| VS Code CLI (`code`) | On PATH | Ready for the VS Code adapter |
| Docker CLI | Installed | Ready for the Docker adapter |
| Node.js | Installed | Not required |
| Everything CLI (`es.exe`) | Not installed | Optional, decided in Phase 3 |

## 1a. With the installer (Phase 57)

Open `JarvisSetup-<version>.exe` from the [releases](https://github.com/PreeyasTumulu/JARVIS/releases). Nothing below is needed then, up to section 4. What is different from running the source:

- Jarvis is in `%LOCALAPPDATA%\Programs\Jarvis`. Your settings are `config\local.toml` there; **Settings file** in the tray menu opens them. An update never touches them.
- The model that the first start picked is in `config\machine.toml`. To take another one, write it into `local.toml` as in section 3.
- Where this guide says `uv run jarvis ...`, open a terminal in that folder and write `.venv\Scripts\python -m jarvis ...`.
- Updates: "update yourself", or **Install Jarvis ...** in the tray menu when there is one. `[updates] check = false` ends the daily look.
- It went wrong? Run the same file again. It repairs what is there and keeps your settings.

## 2. Get the code

```powershell
git clone https://github.com/PreeyasTumulu/JARVIS.git
cd JARVIS
uv sync --extra voice --extra piper
```

`pyproject.toml` sets `python-preference = "only-managed"`, so uv downloads its own Python 3.12 the first time (about 30 MB, per user, no admin). Leave out `--extra voice --extra piper` if you only want text chat.

## 3. Local model (Phase 1)

Llama 3.2 3B is a faster option (about three times, ADR-086): `ollama create jarvis-llama3.2 -f config/ollama/llama3.2-3b.Modelfile`, then `model = "jarvis-llama3.2"` under `[llm.providers.local]` in `config/local.toml`. It answers sooner and makes more odd replies.


```powershell
ollama pull hermes3:8b
ollama pull hermes3:3b
ollama create jarvis-hermes3 -f config/ollama/hermes3-8b.Modelfile
ollama create jarvis-hermes3-3b -f config/ollama/hermes3-3b.Modelfile
ollama run jarvis-hermes3 "Say hi in five words."
```

The Modelfiles set the context window (`num_ctx 8192`), and the ones for Hermes a template that gives it Jarvis's rules together with the tools (ADR-197). Ollama's OpenAI-compatible endpoint ignores context length sent by clients, so it has to be set on the model. `ollama show jarvis-hermes3` should list `tools` under capabilities.

To switch Jarvis to the 3B model, set `model = "jarvis-hermes3-3b"` under `[llm.providers.local]` in `config/local.toml`, or try it for one session with `uv run jarvis chat --model jarvis-hermes3-3b`.

Recommended Ollama environment variables (System Properties, Environment Variables, then restart Ollama):

| Variable | Value | Why |
|---|---|---|
| `OLLAMA_KEEP_ALIVE` | `30m` | Keeps other models loaded for a while. Jarvis's own model no longer depends on it: Jarvis loads it at start and keeps it while it runs (`keep_alive`, ADR-107) |
| `OLLAMA_FLASH_ATTENTION` | `1` | Lower memory use for the context window |
| `OLLAMA_KV_CACHE_TYPE` | `q8_0` | Halves context memory, more of the model fits on the 4 GB GPU |

Check where the model runs with `ollama ps`. A split like `30%/70% CPU/GPU` is expected for the 8B model on this laptop.

## 4. Secrets

```powershell
Copy-Item .env.example .env
```

Fill in only the keys you use. `.env` is gitignored and must never be committed. Phase 4 works with no keys at all; a key adds a faster or more complete source and is picked up automatically.

| Service | Needed from | Key | Free tier (check current limits on signup) |
|---|---|---|---|
| Finnhub | Phase 4 | `FINNHUB_API_KEY` | Free key, per-minute limit, mostly US markets |
| Twelve Data | Phase 4 | `TWELVEDATA_API_KEY` | Free key, daily and per-minute limits |
| Alpha Vantage | Phase 4 | `ALPHAVANTAGE_API_KEY` | Free key, small daily limit |
| CoinGecko | Phase 4 | `COINGECKO_API_KEY` | Free demo key recommended |
| yfinance, Open-Meteo, Frankfurter | Phase 4 | none | No key needed |
| Keenable, for web search (optional) | Phase 62 | `KEENABLE_API_KEY` | Works without a key, up to 1,000 searches an hour; a key of your own gives 100,000 requests a month |
| Groq (optional) | Phase 8 | `GROQ_API_KEY` | Free plan, no card: about 1,000 requests a day for gpt-oss-120b |
| OpenRouter (optional) | Phase 8 | `OPENROUTER_API_KEY` | Free account: about 50 requests a day on free models |

## 5. Your local config

```powershell
Copy-Item config/local.example.toml config/local.toml
```

Set your app allowlist, model choice, app aliases, microphone, hotkeys, and voice there (folder allowlist and home city arrive in later phases). `config/local.toml` is gitignored.

## 5a. Run it (Phase 1)

```powershell
uv run jarvis chat                     # interactive; Ctrl+C stops a command, /quit exits
uv run jarvis chat --speak             # also speak every reply aloud (Piper, or SAPI without it)
uv run jarvis ask "open notepad"       # one command, then exit
uv run jarvis audit --last 20          # recent tool calls with arguments and decisions
uv run pytest                          # unit tests (no Ollama needed)
uv run python scripts/benchmark_tools.py   # model accuracy and latency report
```

Developer hooks (optional): `uv run pre-commit install` runs ruff and the dash check before each commit.

## 5b. Voice (Phase 2)

```powershell
uv run jarvis setup-voice              # downloads Whisper small.en, the Piper voice, wake word + VAD (about 550 MB)
uv run jarvis voice --list-devices     # microphones; the Windows default is marked
uv run jarvis voice                    # push-to-talk
uv run jarvis voice --wake             # push-to-talk plus "Hey Jarvis"
uv run python scripts/voice_selftest.py            # wake word, VAD, and Whisper on synthesized speech
uv run python scripts/voice_selftest.py --agent    # same, then runs the command and speaks the reply
```

| Key or phrase | What it does |
|---|---|
| Hold `Ctrl+Alt+J` | Push-to-talk: speak, and release when done. Also interrupts Jarvis while it talks |
| Tap `Ctrl+Alt+J` | The same without holding: Jarvis stops listening when you pause, or when you tap again |
| Hold or tap `Ctrl+Alt+D` | Dictate into the app in front (section 5w) |
| `Ctrl+Alt+N` | Start the notetaker, and stop it (section 5w) |
| `Ctrl+Alt+O` | Open Jarvis, also when it is not running, after `uv run jarvis shortcut enable` |
| `Ctrl+Alt+X` | Stop: cancels the running command, speech, and any pending question |
| "Hey Jarvis" (with `--wake`) | Starts listening; Jarvis stops recording when you pause for 0.8 s |
| "stop", "cancel", "never mind" | Same as the stop key, handled without the model |
| "yes", "go ahead", "send it" | Approves a confirmation. Anything else, or silence, is a no. `y`/`n` on the keyboard also work |

Hotkeys are registered system wide while Jarvis runs. If one is taken by another app (on this laptop `Ctrl+Alt+Space` was), Jarvis says so at startup; pick another in `config/local.toml` (`[voice]`, `[dictation]`, `[notes]`).

## 5c. Apps, files, and Docker (Phase 3)

```powershell
uv run jarvis index                    # rebuild the app and file indexes now (otherwise automatic)
```

- Jarvis only finds, opens, and reads files inside `[files] allowed_folders`. The defaults are `{documents}`, `{desktop}`, and `{downloads}`, which follow OneDrive (on this laptop Documents and Desktop live in `OneDrive`). `config/local.toml` adds `C:/Internships`. Lists replace, so keep the defaults when you add a folder.
- Optional: installing [Everything](https://www.voidtools.com/) (with its `es.exe` command line tool) makes file search instant and always current. Jarvis picks it up automatically.
- Optional: set VS Code's `window.title` to include `${activeEditorLong}` so "this file" always resolves to the exact path. Without it Jarvis looks the name up in the file index.
- Docker tools need the Docker engine running; Jarvis says so if it is not. Starting and stopping containers always asks first.

## 5d. Data and system tools (Phase 4)

```powershell
uv run jarvis ask "what's Reliance trading at"
uv run jarvis ask "bitcoin in rupees"
uv run jarvis ask "convert 100 dollars to rupees"
uv run jarvis ask "weather tomorrow"            # needs weather.home, see below
uv run jarvis ask "summarize https://www.python.org/about/"
uv run jarvis ask "set the volume to 30"
uv run jarvis chat                              # timers and reminders sound while chat or voice runs
```

- Put your city in `config/local.toml` under `[weather]` as `home = "Hyderabad"` (any city name Open-Meteo knows; "London, UK" style works for ambiguous names).
- `[market.aliases]` maps spoken names to tickers, for example `"reliance" = "RELIANCE.NS"`. `market.prefer_listings` picks NSE over a company's US share. Crypto prices default to `market.crypto_currency` (USD); say "in rupees" or set it to `"INR"`.
- Brightness works only for the laptop's own screen. Screenshots go to `Pictures\Screenshots` (`[system] screenshot_folder`).
- Reminders that came due while Jarvis was closed are announced as missed the next time it starts.

## 5e. Running in the background (`jarvis serve`)

`jarvis serve` runs voice, reminders, the Claude Code bridge, the local API, and the chat window (Phase 32, ADR-103). Open the window with `uv run jarvis ui`, "Open Jarvis" in the tray (or a double click on the icon), or by saying "open Jarvis". It opens in your default browser's app mode, which is Brave here. The old page was removed in Phase 22. Type commands with `jarvis chat`.

The rest of this section describes the old page and is kept for history.

```powershell
uv run jarvis serve                 # opens the page; voice and hotkeys run too if installed
uv run jarvis serve --wake          # also "Hey Jarvis"
uv run jarvis serve --no-voice      # page only
uv run jarvis serve --port 8800 --no-browser
```

- The page lives at `http://127.0.0.1:8765/?token=...`. The token changes every time Jarvis starts, so a bookmark stops working after a restart; use the link Jarvis opens or prints.
- The page is only reachable from this laptop. Other websites cannot talk to it (Origin, token, and Host checks).
- Enter sends, Shift+Enter adds a line, Esc stops. The mic button works like holding `Ctrl+Alt+J`: click, speak, click again. It uses the laptop's microphone, not the browser's, so the browser never asks for microphone access.
- Confirmations show as cards and are also asked aloud when voice is on. Answer either way; the first answer wins.
- `[server] port` and `open_browser` in `config/local.toml` change the defaults.

## 5f. Apps, the browser, contacts, and WhatsApp (Phase 6)

Nothing to install: UI automation uses Windows UI Automation, and Jarvis's browser is the Microsoft Edge that comes with Windows 11 (ADR-040).

**Typing and clicking in apps.** Say the app: "type hello world in Notepad", "click File in Notepad", "press ctrl s in Notepad", "what does the Notepad window say". Apps in `safety.trusted_ui_apps` (Notepad by default) run these without asking; everything else asks first. Messaging apps and terminals always ask; Registry Editor and password managers are blocked.

```toml
[safety]
trusted_ui_apps = ["Notepad", "Calculator"]
```

**Jarvis's browser.** "Search amazon.in for earbuds in your browser" opens Edge in Jarvis's own profile (`%LOCALAPPDATA%\Jarvis\browser-profile`), separate from your everyday browser. Do not sign in to personal accounts there unless you want Jarvis to work in them. Submitting forms and buying ask first; it never types passwords or card numbers.

**Contacts.** Add the people you message, with the names you call them:

```powershell
uv run jarvis contacts add "Amma" "+91 98765 43210" --alias Mom --alias Mummy
uv run jarvis contacts add "Ravi Kumar" "+91 90000 00001" --alias Ravi
uv run jarvis contacts alias "Ravi Kumar" RK
uv run jarvis contacts email "Ravi Kumar" ravi@example.com
uv run jarvis contacts add "Asha" --email asha@example.com   # no phone number
uv run jarvis contacts import C:\Users\you\Downloads\contacts.vcf
uv run jarvis contacts                      # list them
uv run jarvis contacts remove "Ravi Kumar"
```

**Names it should understand.** Jarvis listens for the names in your contacts and in WhatsApp. It sees WhatsApp's names whenever the app is open on your PC, so say "learn my WhatsApp names" once: it scrolls through all your chats and opens none. Importing your phone's contacts (above) helps most. When it is not sure it asks "Did you mean Karthik?", and it remembers your answer. The names stay on this PC.

```powershell
uv run jarvis names                          # what it knows, and what it learned
uv run jarvis names add "Karthik"            # somebody who is in neither
uv run jarvis names teach "cartique" "Karthik"   # how Jarvis writes it, and who it is
uv run jarvis names forget "cartique"
uv run jarvis names clear                    # everything it learned; your contacts stay
```

`[contacts] learn_names = false` in `local.toml` keeps it to your contacts.

To export a .vcf on Android: Contacts app, Fix and manage (or Settings), Export to file. Numbers saved without a country code need one setting:

```toml
[contacts]
default_country_code = "91"
```

**WhatsApp.** You accepted the account risk in RISKS.md R5. Until WhatsApp Web is linked, Jarvis uses the WhatsApp desktop app (installed from the Microsoft Store). To use WhatsApp Web, which can also confirm delivery, link it once:

```powershell
uv run jarvis whatsapp login      # scan the QR code: phone, WhatsApp, Settings, Linked devices
```

Then say "message Mom that I'll be late". Jarvis reads the message back with the contact's name and the last digits of the number, and sends only after you say or click yes. Silence or "no" sends nothing. To force one way, set `[whatsapp] method = "web"` or `"desktop"`.

## 5g. Notifications (Phase 7)

Nothing to install. Windows must allow apps to read notifications: Settings > Privacy & security > Notifications (on this laptop it already was). Jarvis reads only the apps you list, and keeps their text for a week:

```toml
[notifications]
apps = ["WhatsApp", "Claude"]   # display names, as the notification center shows them
keep_days = 7
```

```powershell
uv run jarvis notifications test    # shows a test notification Jarvis can read back
uv run jarvis ask "read my notifications"
uv run jarvis ask "anything new from Ravi"
uv run jarvis notifications         # what Jarvis has kept, newest first
```

While `jarvis chat`, `jarvis voice`, or `jarvis serve` runs, Jarvis checks every 2 s, so a WhatsApp notification that disappears when you read the message on your phone is still kept. Keep the WhatsApp desktop app running with notifications and message previews on, or there is nothing to read. Jarvis does not announce notifications; ask for them.

## 5h. Cloud model, memory, tray, and starting at login (Phase 8)

**Free cloud model (optional).** For heavy questions about public topics ("think harder: why did...", "explain the difference between..."), Jarvis can ask a bigger free model. Create free accounts at [console.groq.com](https://console.groq.com) and [openrouter.ai](https://openrouter.ai) (no card needed), make an API key in each, and put them in `.env` (copy `.env.example` if you have no `.env` yet):

```text
GROQ_API_KEY=gsk_...
OPENROUTER_API_KEY=sk-or-...
```

Without keys everything stays on the local model. Anything about your files, messages, notifications, clipboard, screen, apps, or memory always stays local. To use the cloud only when you say "think harder", set `[router] escalate = "explicit"`; `"never"` turns it off.

**Memory.** "Remember that my manager is Ravi", "who is my manager", "what do you remember about me", "forget that my manager is Ravi" (forgetting asks first). Memories stay in `jarvis.db`.

**Tray and login.**

```powershell
uv run jarvis serve --tray --wake   # try the tray by hand
uv run jarvis startup enable                     # start like that at every login
uv run jarvis startup                            # is it on?
uv run jarvis startup disable
```

The tray icon is blue when ready, red while listening, amber while thinking, green while speaking, and grey with the microphone off. Right-click it for Microphone, Stop, and Quit. At login Jarvis starts through uv's windowless launcher (`uvw`), so no console window opens; its log is in `%LOCALAPPDATA%\Jarvis\logs`.

## 5i. Brave, the Claude Code bridge, your phone, and calls (Phase 9)

**Brave.** Jarvis's own browser follows your Windows default when it is Brave, Chrome, or Edge (`[browser] channel = "auto"`); your `local.toml` pins `channel = "brave"`. Links and site searches ("search youtube for lofi music") open in your normal Brave, where you are signed in. Jarvis's automated windows use their own profiles in `%LOCALAPPDATA%\Jarvis`, never your everyday Brave profile.

**Speech out for typed commands.** `[server] speak_replies = true` (set in your `local.toml`) makes Jarvis say the answer to anything typed on its page too, not only to what you said.

**"Hey Jarvis" check.** With no other Jarvis running:

```powershell
uv run jarvis voice --wake-test 30
uv run jarvis voice --train-wake        # if your "Hey Jarvis" scores stay under the threshold
```

It prints the microphone level and the wake word score every half second; say "Hey Jarvis" and look for `WAKE`. See [TROUBLESHOOTING.md](TROUBLESHOOTING.md) if it does not fire.

**The Claude app by voice (Phase 51).** Nothing to set up. "Type" uses Claude's own microphone while Claude is in front, and that sends your voice to Anthropic. To keep it on this PC, put this in `config/local.toml`:

```toml
[claude]
microphone = "jarvis"
```

**Claude Code asks you through Jarvis.** While `jarvis serve` runs (it starts at login), Claude Code's multiple-choice questions and permission prompts can be answered by voice or on the Jarvis page, and Jarvis says when Claude is waiting or finished.

```powershell
uv run jarvis claude-hook test       # Jarvis asks a test question; answer by voice
uv run jarvis claude-hook install    # adds the hooks to ~/.claude/settings.json (a backup is kept)
uv run jarvis claude-hook status
uv run jarvis claude-hook uninstall
```

Answer a question with its number ("two") or its name; "other: ..." gives your own answer. Permissions need a clear "yes" or "no"; anything else, or silence for two minutes, leaves Claude to ask in the terminal as usual. `[bridge]` in `config/local.toml` turns parts off (`questions`, `permissions`, `announce`).

**Your phone (optional, off by default).** When nobody answers at the PC within `escalate_after_s` (45 s), the question can go to your phone. The question text then leaves this computer.

- ntfy (free): install the ntfy app ([ntfy.sh](https://ntfy.sh)) and subscribe to a long random topic, for example `jarvis-7f3k9q2m4x`. In `config/local.toml`:

  ```toml
  [bridge]
  phone = "ntfy"

  [phone]
  ntfy_topic = "jarvis-7f3k9q2m4x"
  ```

  You get an urgent notification with a button per option (up to three). Permissions go to the phone only with an access token in `.env` (`NTFY_TOKEN`), because anyone who knows a topic name can post to it.
- Twilio (paid, a real call): create an account, buy or verify a number, import [docs/twilio-ask-flow.json](twilio-ask-flow.json) as a Studio flow (Studio, Create new Flow, Import from JSON), then set `phone = "twilio"`, `[phone] number`, `twilio_from`, `twilio_flow_sid`, and `TWILIO_ACCOUNT_SID` and `TWILIO_AUTH_TOKEN` in `.env`. Press the option's number on the keypad, or say it.

**WhatsApp calls (the default).** Keep the WhatsApp desktop app signed in. "Call mom" asks "WhatsApp call Amma (number ending 3210)?" and, on yes, opens the chat and presses Voice call; a short `jarvis-...` code appears in the message box for a moment and is cleared, never sent. "Hang up" ends the call. Leave WhatsApp in front until the call starts.

**Calls through your phone.** Set `[calls] method = "phone_link"` in `config/local.toml`. Pair your Android phone in Phone Link with calls turned on (Bluetooth). Then "call mom" asks "Call Amma (number ending 3210) from your phone?" and, on yes, Phone Link dials. The first time, Windows asks which app opens phone links: pick Phone Link and "Always".

## 5j. Dictation and media (Phase 10)

```powershell
uv sync --extra voice --extra piper   # adds winrt-windows-media-control (a pip package, no system install)
uv run jarvis serve --wake
```

**Dictation.** Click where you want the text (a chat box, an email, VS Code), hold `Ctrl+Alt+D`, speak, and release. Say "comma", "full stop", "question mark", "new line", or "new paragraph" for punctuation and breaks; "um" and "uh" are dropped. Short text is typed; long text is pasted and your clipboard is put back, and it never shows up in Win+V history. A new line is Shift+Enter, so it never sends a chat message. Change the key or the rules under `[dictation]` in `config/local.toml`:

```toml
[dictation]
hotkey = "ctrl+alt+d"
paste_over_chars = 24      # 0 always pastes; a big number always types
spoken_commands = true
remove_fillers = true
```

**Media.** "Pause the music", "resume", "next song", "previous track", "skip this song", and "what's playing" run instantly, without the model. Anything else ("pause the video in Brave", "could you skip to the next track") goes to the model, which uses the same tools. It works with any app that shows up in the Windows volume flyout (Spotify, Media Player, YouTube in Brave); other apps get the keyboard's media keys.

## 5k. Mail and calendar (Phase 11)

**Mail (Gmail).** Jarvis signs in with an app password, not your real password.

1. Turn on 2-Step Verification for your Google account if it is off.
2. Open https://myaccount.google.com/apppasswords, create one named "Jarvis", and copy the 16 letters.
3. Put it in `.env` and your address in `config/local.toml`:

   ```
   MAIL_APP_PASSWORD=abcd efgh ijkl mnop
   ```

   ```toml
   [mail]
   address = "you@gmail.com"
   signature = "Preeyas"      # optional, added under replies
   ```

4. Check it (prints counts only):

   ```powershell
   uv run jarvis mail test
   ```

Then: "any new email?", "emails from Ravi", "read the second one", "reply that I'll send it tonight" (Jarvis reads the reply and the address back and sends only after your yes). Reading never marks anything as read. Outlook or Yahoo work too: set `imap_host` and `smtp_host` under `[mail]`.

**Calendar (Google Calendar).** Open Google Calendar on the web, Settings, pick your calendar under "Settings for my calendars", "Integrate calendar", and copy "Secret address in iCal format". Put it in `.env` (several calendars: separate the links with spaces):

```
CALENDAR_ICS_URL=https://calendar.google.com/calendar/ical/.../private-.../basic.ics
```

```powershell
uv run jarvis calendar test
```

Then: "what's on today", "my next meeting", "am I free on Friday", "what's on next week". Keep the link secret; "Reset" in the same place makes a new one.

## 5l. MCP servers and GitHub (Phase 12)

Jarvis can use tools from MCP servers. Each server is a section under `[mcp.servers]` in `config/jarvis.toml` (or your `local.toml`); only the tools listed there are given to the model, and they ask first unless the server marks them read-only and the section says `trusted = true`.

**GitHub** (already configured; needs Docker Desktop running):

1. Create a fine-grained personal access token at https://github.com/settings/personal-access-tokens: your repositories, read access to issues, pull requests, and contents (add write to issues only if you want Jarvis to open issues and comment).
2. Put it in `.env`:

   ```
   GITHUB_PERSONAL_ACCESS_TOKEN=github_pat_...
   ```

3. Check it, and tell Jarvis who you are on GitHub:

   ```powershell
   docker pull ghcr.io/github/github-mcp-server:v2.0.2
   uv run jarvis mcp list
   uv run jarvis mcp test github
   uv run jarvis ask "remember that my GitHub username is PreeyasTumulu"
   ```

Then: "any open issues on my JARVIS repo", "read issue 12 on JARVIS", "what were the last commits on JARVIS", "open an issue on JARVIS titled wake word misses quiet voices" (asks first).

**Another server** (for example one from https://github.com/modelcontextprotocol/servers):

```toml
[mcp.servers.home]
label = "Home Assistant"
url = "http://homeassistant.local:8123/api/mcp"
headers = { Authorization = "Bearer $HASS_TOKEN" }
keywords = ["light", "lights", "thermostat", "temperature", "living room"]
tools = ["HassTurnOn", "HassTurnOff", "GetLiveContext"]
```

`uv run jarvis mcp tools home` lists everything it offers, with which ones are read-only. Add `trusted = true` only for a server you trust to label its tools honestly, and `[mcp.servers.home.params]` to show the model fewer parameters.

## 5l-2. Jarvis's tools in Claude Code and other MCP clients (Phase 25)

Jarvis can offer some of its own tools to an MCP client. Keep `jarvis serve` running (or start at login on), then add it to the client.

Claude Code:

```powershell
claude mcp add jarvis -- uv run --directory C:\path\to\JARVIS jarvis mcp serve
```

Claude Desktop, in `claude_desktop_config.json`:

```json
{"mcpServers": {"jarvis": {"command": "uv", "args": ["run", "--directory", "C:\\path\\to\\JARVIS", "jarvis", "mcp", "serve"]}}}
```

What is offered is `[mcp_server] tools` in `config/local.toml` (default: weather, calculate, convert_currency, market_data, crypto_price, web_search). Only public tools can be offered: messages, files, mail, notifications, memory, and the screen never are, because these clients send results to a cloud model. A call that needs a yes is asked on Jarvis's voice and terminal ("Claude Code wants to: Open Paint"). Restart the client after changing the list. Its log is `logs\mcp-serve.log` in the data folder; every call is in `uv run jarvis audit`.

## 5m. Faster speech recognition (Phase 13)

Whisper runs about ten times faster on the GPU. It needs NVIDIA's CUDA libraries as pip packages (about 1 GB, nothing system-wide):

```powershell
uv sync --extra voice --extra piper --extra gpu
uv run python scripts/voice_selftest.py      # "heard 'Open Notepad.' in about 130 ms"
```

`[voice] stt_device = "auto"` (the default) uses the GPU when it works and the CPU otherwise; `"cpu"` forces the CPU. To check which Whisper model suits your voice, read 30 commands once and compare (your recordings stay in `%LOCALAPPDATA%\Jarvis\stt-test`):

```powershell
uv run python scripts/benchmark_stt.py --record
uv run python scripts/benchmark_stt.py --mine --models small.en base.en medium.en --device cuda
```

Requests that use none of Jarvis's keywords ("what have I got lined up tomorrow") are routed by meaning with `nomic-embed-text`, which Phase 1 already pulled (`ollama pull nomic-embed-text` if not). Turn it off with `[agent] semantic_routing = false`.

## 5n. Recall and the morning briefing (Phase 14)

Nothing to install: both use `nomic-embed-text`, which is already pulled. For the briefing's weather, set your city in `config/local.toml`:

```toml
[weather]
home = "Hyderabad"
```

Then: "good morning" or "brief me" (weather, today's calendar and reminders, unread email and messages: counts and senders only), "what did I ask about Docker last week", "when did I check the weather". The first command each morning ends with an offer of the briefing; turn it off with `[briefing] offer = false`, or choose the parts with `parts = ["weather", "calendar"]`.

## 5o. Screen reading (Phase 15)

Nothing to set up: Windows OCR and its English language data come with Windows (check with `uv run python -c "from winrt.windows.media.ocr import OcrEngine; print([l.language_tag for l in OcrEngine.available_recognizer_languages])"`). Then: "what does this game window say" (read with OCR when the app shows no text to Windows), "click Save draft in ..." (asks first when it can only be found by reading the screen), "what's on my screen". Turn the fallbacks off with `[ui] ocr_fallback = false`.

## 5p. Notes, spreadsheets, Calculator, and apps later (Phase 26)

- **Notes** go to `Documents\Jarvis Notes`, one Markdown file per day. Change it with `[notes] folder = "D:/Notes"` in `config/local.toml`.
- **Spreadsheets:** "add groceries and 450 to my budget sheet" finds the `.xlsx`, `.xlsm`, or `.csv` in your allowed folders and asks first. If the workbook is open in Excel the row goes into it, unsaved (save it to keep it; Ctrl+Z cannot undo it); otherwise the file is written and a copy of the old one is kept in the data folder's `backups\sheets`.
- **Calculator:** "show 18 percent of 2400 in the calculator" types the sum into Windows Calculator and reads its answer.
- **Apps later:** "close Spotify in 20 minutes" or "open VS Code at 9". Keep Jarvis running; "what's scheduled" and "cancel the spotify one" work like reminders. `[apps] open_wait_s` sets how long opening waits for a window.

## 5q. Spotify, Docker, SSH, and git (Phase 27)

- **Spotify:** create a free app at developer.spotify.com/dashboard (any name; redirect URI `http://127.0.0.1:8888/callback`, unused), then put its client ID and secret in `.env` as `SPOTIFY_CLIENT_ID` and `SPOTIFY_CLIENT_SECRET`. "Play lofi beats on spotify" then finds and starts it in the Spotify app. `[spotify] market` is the country to search (default IN).
- **Docker projects:** `[docker.projects.shop]` with `path = "C:/Projects/shop"` (the folder with the compose file) lets "start the shop project" run `docker compose up -d` and wait until it is ready. "Run redis on port 6379" runs an image. Both ask first.
- **SSH:** `[ssh.profiles.pi]` with `host`, `user`, `port`, and `key` (for example `"~/.ssh/id_ed25519"`). "Connect to my pi" opens Windows Terminal with the session; you type in it.
- **Git:** `[git.repos]` with `jarvis = "C:/Projects/JARVIS"`. "What changed in jarvis", "commit it", "push it": the commit and the push each ask first. `[git] remote` is the remote to push to (default origin).

## 5r. The screen and the daily news (Phase 28)

- **"What's on my screen"** uses `gemma3:4b` on Ollama (`ollama pull gemma3:4b`, about 3.3 GB) with Windows OCR. Nothing leaves the laptop. `[vision] model` picks another vision model; `[vision] enabled = false` turns it off. "Read my screen" still reads the text word for word with OCR alone.
- **"What's new in AI"** reads the feeds in `[news] feeds` and saves the digest with links in `Documents\Jarvis News`. It is written by Groq when `GROQ_API_KEY` is set (the news is public) and by the local model otherwise. Add or remove feeds in `config/local.toml`; the morning briefing says how many stories there are (`[briefing] parts` includes `news`).

## 5s. Your phone (Phase 29)

Free, no account needed (ADR-098):

1. **KDE Connect** is already on this laptop (Microsoft Store: "KDE Connect"). Install KDE Connect on the phone (Play Store or F-Droid), keep both on the same Wi-Fi, then on the PC open KDE Connect, choose the phone, press **Pair**, and accept on the phone. Allow its notification permission, and in Android's battery settings let it run unrestricted.
2. Check it: `kdeconnect-cli --list-devices` should say `paired and reachable`. Then "find my phone" rings it, "send the clipboard to my phone" asks and sends, and "remind me on my phone at 7 to call the bank" rings it at 7. The ring screen shows only KDE Connect's **Found it** button; tap it and the reminder's text is the newest notification. With an ntfy topic set (step 3), the reminder also arrives there as a titled alert.
   If the PC says `paired and reachable` but nothing reaches the phone, the phone may not count itself paired (R72): run `kdeconnect-cli --unpair -d <id>`, then `kdeconnect-cli --pair -d <id>`, and accept on the phone.
3. **Away from home (optional):** install the ntfy app, subscribe to a long random topic, and set it in `config/local.toml` as `[phone] ntfy_topic = "..."`. Alerts and Claude Code's questions (with answer buttons) then reach the phone anywhere. In ntfy's topic settings, "Keep alerting for highest priority" makes urgent pushes ring until you look.
4. With several phones paired, set `[phone] device = "Pixel 8"` (the name KDE Connect shows). `[bridge] phone = ""` turns the phone off for Claude Code's questions.

### The Jarvis app on your phone, linked (Phase 58)

This is the Android app in this repository, which does things in your phone's apps. It is separate from KDE Connect above.

1. Install it as [android/README.md](../android/README.md) says.
2. Say "link my phone" on the PC, or choose **Link your phone** in the tray menu. A page shows a code for five minutes. The first time, Windows asks whether Jarvis may be reached: allow it on **private networks**.
3. In the app press **Link with your PC**, point the camera at the code, and say yes.

**Away from home:** install [Tailscale](https://tailscale.com) (free for one person) on the PC and the phone, sign in to both with the same account, and link again. Nothing else to set up, and nothing to open in your router.

```toml
[link]
enabled = true   # false: nobody can link a phone
port = 8766
```

**With no network at all:** in the app under **With no network**, press **Get the model (2.5 GB)** while the phone is on Wi-Fi. It needs Android on a 64-bit phone with 6 GB of memory and 3 GB of free space. **Get the speech pack** lets Android hear you offline. The phone uses its own model only when your PC cannot be reached.

If the phone cannot reach the PC, see R114 in [RISKS.md](RISKS.md): most often the Wi-Fi counts as a public network in Windows.

### Around the notch (Phase 59)

Nothing to set up. Each part can be switched off in `config/local.toml`:

```toml
[notch]
music = false        # the song that plays
progress = false     # downloads, copies, installers
calendar = false     # an appointment within ten minutes
drop_files = false   # files dropped on the notch
```

"Show the lyrics" asks once, because the title and the artist then go to [LRCLIB](https://lrclib.net). "Hide the lyrics" ends it.

## 5t. Claude Code by voice, and running code in Docker (Phase 34)

Needs Claude Code installed and signed in, and `jarvis serve` running so Claude's questions can reach you. Check the sign-in with `echo hi | claude -p`: if it says the OAuth token has expired, run `claude auth login` (the desktop app's sign-in does not count).

1. Name your projects in `config/local.toml`:

   ```toml
   [claude.projects.jarvis]
   folder = "C:/Internships/SELF_PROJECTS/JARVIS"
   runner = "jarvis"          # optional, for "run it in Docker"
   ```

2. Say:
   - "open Claude for jarvis": a window on the latest session.
   - "open my phone fix session in Claude": a session by its name (rename one with `/rename` in Claude Code).
   - "which Claude sessions do I have in jarvis": the latest five.
   - "tell Claude in jarvis to add a test for the phone module": asks first and shows the exact prompt. Claude then works in the background, the chat shows what it changes, and Jarvis says a summary at the end. Each edit or command asks you again ("Claude wants to edit app.py").
   - "... so I can watch": the same prompt, sent in a window instead.
   - "stop Claude": ends a background run.
3. **Running the code:** add a runner, then say "run the jarvis code in Docker". It asks first and reports the exit code and the last lines.

   ```toml
   [docker.runners.jarvis]
   image = "python:3.12-slim"
   command = ["python", "main.py"]
   folder = "C:/Internships/SELF_PROJECTS/JARVIS"   # mounted read-only at /work
   network = false                                  # no internet unless true
   ```

   The image must exist or be pullable, and Docker Desktop must be running. The folder is read-only, so a command that writes there fails; write to /tmp in the container instead.

## 5u. The model kept loaded, and rewriting selected text (Phase 35)

Nothing to install.

1. **The model stays loaded.** When Jarvis starts, it loads its local model (about 15 s for Hermes 3 8B), keeps it loaded while it runs, and unloads it when Jarvis stops. To free the GPU sooner, for example while gaming, set a time instead:

   ```toml
   [llm.providers.local]
   keep_alive = "30m"     # "-1" (the default) keeps it while Jarvis runs
   ```

2. **Rewriting the selection.** Select text in any app (Word, a mail, a chat box, Notepad), then say with push-to-talk or "Hey Jarvis":
   - "make this shorter", "make it more formal", "make this sound friendlier"
   - "fix the grammar", "fix the spelling in this"
   - "translate this to Hindi", "rewrite this as a bulleted list"

   Jarvis copies the selection, has the local model rewrite it, and shows or reads you the new text. Say yes and it replaces the selection; Ctrl+Z in the app undoes it. Apps in `safety.trusted_ui_apps` (Notepad by default) skip the question. Ask by voice: a command typed into Jarvis's own window finds Jarvis in front, not your app. Terminals are never touched, because Ctrl+C there stops a command.

## 5v. The notch, working in an app, and modes (Phases 36 to 38)

Nothing to install. After `git pull`, run `uv sync --extra voice --extra piper` and start Jarvis as usual.

- **The notch** shows by itself while `jarvis serve` runs. See it first with `uv run jarvis notch demo`. Too small or too big: `[notch] scale = 1.25`. Off: `[notch] enabled = false`. Without the small lip at the top edge: `lip = false`. Without movement: `motion = "calm"` (by default it follows Windows' Animation effects). If your graphics driver makes trouble: `graphics = false`.
- **Hold to say yes:** what cannot be undone has a button that you hold for a second. For more than that, name the tools in `config/local.toml`:

  ```toml
  [safety]
  hold_to_confirm = ["send_email", "send_whatsapp"]
  ```

  By voice you say yes, as always.
- **Undo:** after a request with several changes, or one that moved files, a button beside the answer takes all of it back. So does "undo that".
- **Working in an app:** open the app, then say the whole task: "in Paint, make the canvas 800 by 600". Say yes once. Any key, click, or real mouse movement stops it. `[operate]` sets the limits. `jarvis audit` shows every step.
- **Modes** live in the config. Add your own in `config/local.toml`:

  ```toml
  [modes.gaming]
  names = ["valorant", "valo"]
  open = ["Discord"]
  close = ["Visual Studio Code"]      # asks unless it is in safety.safe_to_close
  volume = 60
  theme = "dark"
  ```

  Say "start gaming mode" and "exit this mode".

For the phone app, see [android/README.md](../android/README.md).

## 5w. Shortcut keys, dictation, and the notetaker (Phase 40)

```powershell
uv sync --extra voice --extra piper   # adds SoundCard, a pip package
uv run jarvis shortcut enable         # once: Ctrl+Alt+O opens Jarvis from anywhere
uv run jarvis serve --tray --wake
```

**Dictation, like Wispr Flow.** Hold `Ctrl+Alt+D`, talk, let go: the text is where your cursor is. Or tap it, talk with your hands free for as long as you like, and tap it again. The notch shows the words while you say them. Everything stays on this PC.

- "New line", "comma", and "full stop" work as before. "Scratch that" takes back your last sentence.
- **Teach it your words.** This makes the biggest difference to accuracy. List the names, products, and terms you use:

  ```toml
  [dictation]
  words = ["LangGraph", "ChromaDB", "Supabase", "Hyderabad", "Srinivas"]

  [dictation.snippets]
  "my address" = "12 Main Road, Pune"
  ```

  Say "my address" in a sentence, or alone, and the text on the right is written. Put real ones in `config/local.toml`, which stays out of the repo.
- **If you also run Wispr Flow,** the keys do not clash with its default Ctrl+Win.

**The notetaker.** Press `Ctrl+Alt+N`, say "take notes", or use the tray. It hears your microphone and whatever the PC plays, so both sides of a call in any app are in the notes. The notch counts up while it listens. Press the key again (or say "stop taking notes") and the notes are written to `Documents\Jarvis Notes\Meetings`: a summary, action items, decisions, and the whole transcript with the time and "You" or "Them".

- A short thought works too: press, say it, press. It goes into today's notes.
- Afterwards ask: "what were the action items", "what did they say about the budget", "open my meeting notes from yesterday".
- **Tell people that you are taking notes.** In many places the law asks for it, and it is fair anyway. The sound is never stored, but what they say is written down.
- Headphones give cleaner notes: without them your microphone hears the others as well.

**If your PC has an NVIDIA GPU,** `uv sync --extra voice --extra piper --extra gpu` puts Whisper on it, and it is several times faster again.

**Measure it yourself.** Every dictation writes a line to the log: how long the sound was and how long you waited. `scripts/benchmark_stt.py --record` and `--mine` compare settings on your own voice.

## 5x. Hands-free, typing by voice, and better prompts (Phase 43)

Say **"start listening"**, or tick **Hands-free** in the tray menu. From then on just say what you need, without a key or a name:

| You say | What happens |
|---|---|
| "open calculator", then "ten plus ten" | the sum is typed into Calculator, and you hear 20 |
| "play the song", "next song", "volume up" | it does it at once |
| "open a new tab in Brave", "next tab", "close this tab" | the tab changes in your own browser; closing asks first |
| "open Claude", then "type" | everything you say next is written there, until "stop typing" |
| "type buy a pen in Notepad" | only those words, in Notepad |
| "improve my prompt" | the text box you are in is rewritten as a better prompt; Ctrl+Z brings yours back |
| "did you eat?" to somebody else | nothing: it is not shown or kept |
| "stop", "stop listening" | ends the work, or the listening |

- **If it ignores you,** say "Jarvis" first, or at the end. The name always counts.
- **If it acts on talk,** add the sentence to `tests/fixtures/addressed.yaml`, the list it is measured on, and run `uv run python scripts/benchmark_addressee.py`.
- **To start it every time,** put this in `config/local.toml`:

  ```toml
  [voice]
  hands_free = true
  ```

- **Try it without speaking:** `uv run python scripts/hands_free_selftest.py`. Nothing is opened or typed.

**Several things at once (Phase 56).** Just give the next command. "What are you working on" says what still runs, "stop the background task" or "stop the flights task" ends one. In `local.toml`:

```toml
[voice]
talk_over = false      # do not listen while Jarvis speaks
head_start = false     # do not open the first app before you have finished
```

While you talk over it, Jarvis talks on until it knows that you mean it, and in longer answers it becomes quieter meanwhile.

Talking over Jarvis needs the Piper voice, the wake word or hands-free, and a microphone that Windows clears of the PC's own sound.

**The first start (Phase 55).** Jarvis says hello and shows three things to say, one after the other. Each is ticked off when it has happened. **Skip** ends it. "Show me around" plays it again, and "what can you do" says it in two sentences.

**Light around the screen** means that Jarvis is listening to you. In `local.toml`:

```toml
[notch]
edge_light = false     # no light around the screen

[voice]
first_minute = false   # no hello and no offer to learn your voice
```

**Hindi and Hinglish (Phase 54).** Typed requests work at once: "notepad kholo", "volume kam karo", in Latin or Hindi letters. For the microphone say **"understand Hindi"** once. It asks, and fetches 32 MB from Hugging Face.

| Say | For |
|---|---|
| "chrome kholo", "notepad band karo" | apps and sites |
| "gaana roko", "agla gaana", "arijit singh ke gaane chalao" | music and videos |
| "volume thoda kam karo", "brightness badhao" | the laptop |
| "paanch minute ka timer lagao", "kal subah saat baje yaad dilana ki bank jaana hai" | timers and reminders |
| "priya ko message bhejo ki main pahunch gaya", "mummy ko phone lagao" | people; asks before it sends or calls |
| "aaj mausam kaisa hai", "kal meri kitni meeting hain" | questions |

- **English goes on as before.** You can mix the two from one sentence to the next.
- **Anything else in Hindi** is translated by the model on your PC first and takes a second or two longer.
- **Answers are in English.**
- **"Stop understanding Hindi"** deletes the files again.

**Only your voice (Phase 53).** Say **"learn my voice"**, or choose it in the tray menu, and read the five sentences on the notch, one after each beep. Jarvis also offers it at the first start. The first time it fetches one file of 26.5 MB.

| Who talks | Without a key | With the talk key held | "Yes" to something risky | "No" and "stop" |
|---|---|---|---|---|
| you | works | works | counts | count |
| somebody else | nothing happens | works | does not count | count |

- **Read them where you use Jarvis,** with the microphone you use. With a new microphone, say "learn my voice" again.
- **If it turns you away,** say it again a little longer, or hold the talk key. It gets better with use.
- **"Forget my voice"** deletes everything, and Jarvis listens to everybody again.
- **It is a filter, not a lock.** A recording of you sounds like you. What is risky still asks.
- **Private:** the recordings and what Jarvis made of them are in `%LOCALAPPDATA%\Jarvis\voice` and go nowhere.
- **Try it without speaking:** `uv run python scripts/your_voice_selftest.py`. Your own voice is not touched.

## 5y. Your apps by voice, and which ones may open freely (Phase 44)

**Allow your apps once.** Open the chat window ("open Jarvis", or the tray) and press **Your apps**. Every app has two switches:

| Switch | What it does |
|---|---|
| Open | "open ..." and "switch to ..." no longer ask |
| Click, type | "click ...", "press ...", and "type ... in ..." no longer ask in this app |

**Open all freely** switches the first one on for every app. Changes work at once. WhatsApp and other messaging apps and terminals keep asking before clicks, Jarvis never clicks in password managers, and Send, Delete, and Pay ask everywhere.

| You say | What happens |
|---|---|
| "open Brave" | the window that is open comes to the front; "open a new Brave window" makes another |
| "open a new tab and search for flights to Goa" | one new tab with the results |
| "go back", "refresh the page", "scroll down", "scroll to the bottom" | in the window in front |
| "click Reply", "press Control S" | in the window in front; asks unless you allowed the app |
| "what's new on WhatsApp" | who wrote, and how many messages; opens nothing |
| "open WhatsApp and open College Friends" | that chat, with the cursor in the message box |
| "read this chat" | its last messages |
| "reply I'll be there at six" | reads back the chat's name and the words; "yes" sends |
| "type", your message, "send it" | writes what you say, then reads it back; "yes" sends |
| "open Claude, switch to my portfolio project, and start a new session" | a new session in that project's folder; Claude may ask you about the folder first |

- **If an app's name is misheard,** add what Jarvis hears to `config/local.toml`:

  ```toml
  [apps.sounds_like]
  "bray" = "Brave"
  ```

- **If "open" starts a second window,** the app's program has another name than the app. Look it up in Task Manager under Details, and add it without `.exe`:

  ```toml
  [apps.process_names]
  "WhatsApp" = "WhatsApp.Root"
  ```

- **Claude projects** are found by themselves, from the folders where you used Claude Code. Others go under `[claude.projects]`.

## 5z. What you mean (Phase 46)

You do not have to say it all. Nothing needs to be switched on.

| After | You say | What happens |
|---|---|---|
| "turn it up" | "a bit more", "too loud", "again", "undo that" | the same thing, less or more or back |
| a list of files, emails, videos, or results | "open the second one", "the one about sales" | that one; if two fit, it asks |
| "open YouTube" | "no, in Chrome", "close it" | the same page there; the tab |
| "set a timer for 5 minutes" | "make it ten" | the old timer goes, a new one comes |
| "message Mom I'm on my way" | "call her", or "no, to Ravi" at the question | it asks again with the change |
| a task that is running | "no, the other file" | the task goes on with the change |
| "stop" | "continue" | the rest of it, nothing twice |
| looking at a page, or marking some text | "what is this about", "explain this" | it reads that and answers |

**From now on.** Say it once, and it counts until you say "forget ...":

- "use Chrome for web pages", or "use this browser for web pages"
- "use Spotify for music": then "play some jazz" goes there
- "my city is Pune": then "what's the weather" means Pune
- "by editor I mean Visual Studio Code"
- "when I say work time, open Notepad"

"What do you remember?" lists them. They never skip a question: what asked before still asks.

## 5aa. Inside a window (Phase 47)

Name the app, or say "on this page" for the page you look at. Nothing needs to be switched on.

| You say | What happens |
|---|---|
| "in Settings, turn on night light" | the switch is set; if it is on already, it stays on |
| "in Paint, set the width to 800" | the box gets the new value in place of the old one |
| "on this page, choose Express delivery" | that option |
| "click Save in Work address", "click the second Save" | that one; if it is open which, Jarvis asks |
| "right click Milk", "double click Bread", "drag Eggs to the Done list" | the same with the mouse; in File Explorer it asks before opening or moving |
| "in Notepad, replace cat with dog everywhere, using Replace in the Edit menu" | several steps, after one yes |

Afterwards Jarvis looks at the window. "I clicked it, but I see no change" means just that.

## 5ab. Everyday work (Phase 48)

Nothing needs to be switched on. For emails and events you have to be signed in to Google in the browser that Jarvis opens.

| You say | What happens |
|---|---|
| "move all the PDFs in Downloads to a folder called Bills" | the question names the files; after your yes they move |
| "rename my resume to Resume 2027", "tidy up my Downloads folder" | the same |
| "undo that", "put the files back" | they go back where they were |
| "what is the total of Amount by category" | an answer from the sheet that is open in Excel |
| "sort by Amount, highest first", "highlight the duplicates in Name", "make a pie chart of Amount by Category" | done in Excel after your yes, and not saved |
| "email Ravi that I'll be late" | Gmail opens with it filled in, Jarvis reads it out, and your yes sends it |
| "Ravi's email is ravi at example dot com" | kept in the contact book after your yes |
| "schedule a call with Ravi tomorrow from 4 to 5" | Google Calendar opens with it filled in, and your yes saves it |
| "move the dentist to Friday at 5", "push the review by 30 minutes" | the same for an event that is there; needs the calendar's secret link (5k) |

An hour without "am" or "pm" is taken as one between 8 in the morning and 8 in the evening. The question always says which.

## 6. Windows settings

| Setting | Path in Settings | Needed from |
|---|---|---|
| Microphone for desktop apps | Privacy and security, Microphone, "Let desktop apps access your microphone" | Phase 2 |
| Notification access | Privacy and security, Notifications, allow apps to access notifications (already on here) | Phase 7 |

Run Jarvis as your normal user, not as administrator. Windows blocks a normal process from automating elevated windows (Task Manager, admin terminals). That is intended.

## 7. Phase-specific installs

| Phase | Command | What it does |
|---|---|---|
| 2 | `uv sync --extra voice --extra piper` | faster-whisper, openWakeWord, sounddevice, Piper |
| 6 | `uv run playwright install chromium` | Only if you set `[browser] channel = "chromium"`; the default follows your default browser, Brave here (ADR-049) |

Voice models (Whisper, wake word, TTS voices) download on first use, or ahead of time with `uv run jarvis setup-voice`, into `%LOCALAPPDATA%\Jarvis\models`.

## 8. Where Jarvis keeps data

`%LOCALAPPDATA%\Jarvis\`

| Path | Contents |
|---|---|
| `jarvis.db` | Preferences, contacts, history, audit log, app and file indexes, API cache, reminders |
| `logs\` | Rotating log files |
| `models\` | Downloaded voice and wake word models |
| `browser-profile\` | Jarvis's browser profile (cookies of sites it visited) |
| `whatsapp-profile\` | WhatsApp Web, linked to your phone (treat as sensitive; unlink from your phone and delete it to remove) |
| `bridge.json` | While `jarvis serve` runs: the port and a random token the Claude Code hook uses (ADR-051) |
| `logs\claude-hook.log`, `logs\startup-hang.txt` | The hook's own log; where startup was stuck, if it ever was |
| `jarvis.db.corrupt-*` | Only after a damaged database was found at startup: the old file, kept untouched (ADR-043) |

None of this is inside the repository.

## 8a. The wake overlay (Phase 18, removed in Phase 22)

The overlay was removed with the page (ADR-081). An old `[overlay]` section or `[server] open_browser` in `config/local.toml` is ignored, so you do not have to delete them.

## 9. Troubleshooting

Moved to [TROUBLESHOOTING.md](TROUBLESHOOTING.md).
