# Risks and Windows reliability

Things that are unreliable, fragile, or risky, written down before building so they are handled on purpose instead of discovered later. Each risk has a mitigation and the phase where it matters.

## Risk register

| # | Risk | Likelihood | Impact | Mitigation | Phase |
|---|---|---|---|---|---|
| R1 | Hermes 3 8B does not fit in 4 GB VRAM, replies are slow | High | Medium | KV cache quantization, keep-alive, stable prompt prefix, benchmark against `hermes3:3b`, fast path for "stop" | 1 |
| R2 | A small model picks the wrong tool or wrong arguments | Medium | Medium | Policy gate, confirmations, argument validation, benchmark suite, tool retrieval if accuracy drops | 1, 4 |
| R3 | 16 GB RAM is tight with LLM, Whisper, Playwright, Docker Desktop, and your own apps | Medium | Medium | STT on CPU with a small model, DuckDuckGo instead of SearXNG, lazy-load voice and browser components | 2, 6 |
| R4 | Notification listener does not work from unpackaged Python | Spike passed | High for Phase 7 | Reading and polling work, events do not: a 2 s poll, an app allowlist, text kept 7 days (ADR-044) | 7 |
| R5 | WhatsApp automation breaks or risks the account | Medium | High | You accepted the risk (ADR-037); read back and explicit yes on every send, low volume, WhatsApp's own click-to-chat links, selectors in one file, desktop fallback, never two sends | 6 |
| R6 | UI automation is flaky on some apps | High | Medium | Prefer CLI adapters, UIA only where needed, paced typing read back afterwards, focus checked before every burst, clear failure messages | 6 |
| R7 | Prompt injection from web pages, files, or notifications | Medium | High | Untrusted-data wrapping, policy gate in code, confirmations cannot be answered by tool content | All |
| R8 | Wake word false triggers, especially from Jarvis's own voice | Low | Low | No wake word while Jarvis says its own name (ADR-196), threshold tuning, push-to-talk as the reliable path | 2, 61 |
| R9 | Unofficial data sources (yfinance, ddgs) and free services (Keenable, R121) change or rate limit | High | Low | Provider fallback chains, caching, circuit breakers | 1, 4 |
| R10 | Other websites talking to the local UI | Low | High | 127.0.0.1 bind, Origin check, per-launch token, Host check, no framing (ADR-035); verified against the running server | 5 |
| R11 | A stuck Windows call cannot be cancelled instantly | Medium | Low | Cooperative cancellation, per-tool timeouts, work isolated on worker threads | 1, 6 |
| R12 | Private data reaches a cloud model | Low | High | Fresh public-only cloud context, public read-only tools, a guard that raises, private topics stay local, tests with a fake cloud that records everything (ADR-045) | 8 |
| R13 | Microsoft Store Python hides Jarvis's data (AppData redirection) | Happened | Medium | uv-managed Python only (ADR-019), CLI warning, data moved | 2 |
| R14 | Wrong or silent microphone, hotkeys owned by other apps | Happened | Medium | Startup mic silence check, `--list-devices`, name-based device selection, hotkey conflict warnings | 2 |
| R15 | The model misreads tool data in its answer (said a stopped container was running) | Medium | Low | Short summaries computed in code, ask for details when it matters; revisit with a larger or cloud model | 3 |
| R16 | Tool choice degrades as tools are added (80% with 16 tools, 67% with 31, 77% with 40, where most misses are empty replies to the long prompt) | Happened | Medium | Keyword routing (87% in Phase 3, 89% in Phase 4, 91% in Phase 6), clear tool descriptions, errors that guide a retry, a retry for empty replies, benchmark per phase | 3, 4, 6 |
| R17 | Prompt injection leaks private data through a web request | Low | High | `egress` tools confirm when private data and outside content are both in context (ADR-029), local addresses blocked | 4 |
| R18 | Brightness control only reaches the built-in screen | Certain | Low | WMI covers laptop panels; external monitors get a clear message instead of a fake success | 4 |
| R19 | Reminders do not sound when Jarvis is not running | Certain | Medium | Missed reminders are announced at the next start; start at login in Phase 8 | 4, 8 |
| R20 | Market data is delayed, or wrong for an ambiguous name | Medium | Low | Providers report the latest price they have; the spoken name says which company was used; aliases in config | 4 |
| R21 | Output redirected to a pipe or file crashed on non-ASCII text (cp1252) | Happened | Medium | The CLI switches redirected output to UTF-8 at startup | 5, 8 |
| R22 | The page shows private data (files, clipboard, audit log) to whoever uses the browser | Medium | Medium | Local only, per-launch token; lock the laptop when you leave it | 5 |
| R23 | Playwright's Chromium does not start on this Windows build | Happened | Medium | Edge is the default browser (ADR-040); Chromium stays an option | 6 |
| R24 | The database lost pages and stopped accepting audit entries | Happened | High | Quick check at every start, damaged file kept and rows salvaged (ADR-043) | 6 |
| R25 | An 8B model does not chain browser steps, and claims steps it did not do | Happened | Medium | Open and search in one call (ADR-038), a hint after each step, the tool log shows what really ran | 6 |
| R26 | Websites block or challenge automated browsers | Medium | Low | Jarvis reports the page as it is and never tries to get past a bot check or CAPTCHA | 6 |
| R27 | A WhatsApp Web update breaks sending | High | Medium | Selectors in one file, nothing is sent unless the message is seen in the box first, desktop fallback | 6 |
| R28 | A small model fills optional arguments with the examples from their description | Happened | Medium | No example names in argument text, filler values ignored, fewer optional arguments (ADR-044) | 7 |
| R29 | Notifications are missed or arrive without text | Medium | Medium | Poll every 2 s while Jarvis runs, store what is seen; WhatsApp desktop running with previews on | 7 |
| R30 | Free cloud tiers change, throttle, or log prompts | High | Low | Two providers then local, daily caps under the limits, cooldown after errors, only public questions sent | 8 |
| R31 | The local model leaks a private fact into a web search | Happened | Medium | Memories offered before web search, memories count as private, `web_search` and `open_url` are now egress tools (ADR-046) | 8 |
| R32 | Starting at login: the microphone is always open, Ollama may not be up yet | Medium | Low | Tray Microphone switch, local-only audio, Jarvis falls back with a clear message until Ollama answers | 8 |

## Details

### R1. Hardware budget for the local model

- `hermes3:8b` is 4.7 GB at its default quantization. The RTX 3050 Laptop GPU has 4 GB, so Ollama will put part of the model on the CPU. Expect noticeably slower generation than a model that fits fully.
- Prompt processing matters as much as generation. Tool schemas add a few thousand tokens to every request. Keeping the system prompt and tool list identical within a session lets Ollama reuse its cache.
- Phase 3 replies: list-shaped tool results made the 8B model write long markdown lists (40 to 60 s of generation). Spoken summaries and a reply instruction brought this down to a few seconds (ADR-027).
- `hermes3:3b` (2.0 GB) fits on the GPU and is faster, but in the Phase 1 benchmark it produced malformed tool calls (the function name in the arguments field, no tags) and called no tools at all. See [benchmarks/phase1.md](benchmarks/phase1.md).
- Measured in Phase 1: `hermes3:8b` picks the right tool on 20 of 20 test commands at about 3 seconds per model call, so a typical command (tool call, then a spoken answer) takes 5 to 7 seconds. The Ollama settings in SETUP.md (flash attention, q8_0 KV cache) should move more of the model onto the GPU.
- faster-whisper on the GPU would compete for the same 4 GB, which is why STT runs on CPU by default.

### R4. Notifications (Windows UserNotificationListener)

What is known before the spike:

- Windows exposes notifications through `UserNotificationListener`. Access requires your explicit permission, and a denial is sticky: after "Denied", only the Settings app can re-enable it ([RequestAccessAsync docs](https://learn.microsoft.com/en-us/uwp/api/windows.ui.notifications.management.usernotificationlistener.requestaccessasync)).
- Developers using unpackaged desktop apps (WinForms, WPF) report that access returns "Allowed" but subscribing to the `NotificationChanged` event fails with "Element not found" (0x80070490), and that the fix was packaging the app with MSIX ([report 1](https://windows-hexerror.linestarve.com/q/so66083903-c-net-usernotificationlistener-element-not-found), [report 2](https://windows-hexerror.linestarve.com/q/so66657872-access-to-windows-notification-from-wpf)).
- Polling with `GetNotificationsAsync` ([docs](https://learn.microsoft.com/en-us/uwp/api/windows.ui.notifications.management.usernotificationlistener.getnotificationsasync)) is the more likely path for a Python process. A Python example using pywinrt with the listener exists ([Zenn article](https://zenn.dev/sharl/articles/2bd2ff1ee51db4)), but none of this is verified on this laptop yet.

Other limits:

- Only notifications still in the notification center are visible. Dismissed ones are gone.
- Apps that disable notifications or hide previews (WhatsApp has a setting for this) give Jarvis nothing to read.
- The listener sees **every** app's notifications, including OTPs and bank alerts mirrored from your phone. Jarvis will filter by an app allowlist and treat everything as private.
- Notification text can contain messages written by other people. It is always data, never instructions.

If the spike fails: options are an MSIX "sparse package" to give the Python process an identity (complex), or WhatsApp-only notifications by polling unread chats in WhatsApp Web.

**Spike results (2026-10-15, this laptop, Windows 11 build 26300, pywinrt 3.2.1, `scripts/spike_notifications.py`):**

| Check | Result |
|---|---|
| `get_access_status()` | `ALLOWED` already, so no prompt was shown and `request_access_async()` was not needed |
| `get_notifications_async(TOAST)` | 29 notifications from 4 apps in 70 ms; title and text readable for every one |
| Own test toast | read back exactly (app "Windows PowerShell", both text lines) |
| Poll and diff by id, every 0.5 s | a new toast was seen 0.6 s after it was shown |
| `add_notification_changed` | fails with 0x80070490 "Element not found", as reported for unpackaged apps |
| WhatsApp desktop | its notifications carry two text lines (chat or sender, then the message), so previews are on; app id `5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App` |
| Removing a notification | works for the spike's own toasts |

The spike printed only counts per app and text lengths, never other apps' text. After the build, a live check with the real allowlist kept 8 Claude and 3 WhatsApp notifications (all with text) and ignored Armoury Crate and Windows Security; the watcher stored a new notification within about 2 s without being asked. What it means: reading works from plain Python and polling is fast enough, so no MSIX package is needed; the event subscription is not available, so changes must be found by polling. Notifications stay in the center for days (the oldest here was three days old), so the first poll after a start sees a backlog, which Jarvis must treat as "already there", not new.

### R5. WhatsApp automation

- WhatsApp's terms do not allow automated or unofficial clients. Automating WhatsApp Web carries a real, if small for low-volume personal use, risk of the account being restricted or banned. You accepted this at the start of Phase 6 (ADR-037).
- WhatsApp Web's page structure changes without notice, which breaks selectors. They are kept in `tools/messaging/selectors.py`. The signed-in selectors (message box, Send button, sent message, ticks) were written against a stand-in page (`tests/fixtures/whatsapp_web.html`) and are unconfirmed until your first real send; the logged-out page (the QR code) was checked against the real site in Edge.
- Jarvis only presses Send after it sees exactly your message in the box, and falls back to the desktop app only when Web never got that far, so a broken selector means "not sent", never "sent twice".
- The desktop fallback uses the `whatsapp://send` link, which needs the contact's phone number, and presses Enter only after your yes and after reading the message box through UI Automation. That read was not exercised live (it would need a real chat), and the app cannot say whether the message was delivered.
- WhatsApp Web lives in its own profile, `%LOCALAPPDATA%\Jarvis\whatsapp-profile`, which holds a logged-in session. Anyone with that folder can read your chats. It is never in the repository, and the browser the model drives (`browser-profile`) never shares it. To unlink, remove the device in WhatsApp on your phone (Linked devices) and delete the folder.
- Groups and contacts without a phone number cannot be messaged yet.

### R6. UI automation quirks on Windows

- **Elevated windows:** a normal process cannot automate windows running as administrator (UIPI). Jarvis runs as a normal user by design.
- **Electron and web-based apps** (VS Code, Claude desktop, Docker Desktop, many others) expose thin or incomplete accessibility trees. CLI adapters and keyboard shortcuts are preferred for them.
- **Focus stealing protection:** Windows sometimes refuses to bring a window to the front, so focus can silently fail. Jarvis verifies focus after each attempt.
- **DPI scaling:** coordinate-based PyAutoGUI clicks are wrong unless the process is DPI aware. Jarvis sets DPI awareness at startup and uses coordinates only as a last resort.
- **Secure desktop:** UAC prompts and the lock screen cannot be automated at all. That is a Windows security boundary.
- **COM threading:** pywinauto and Shell COM objects must stay on one thread with COM initialized. All UI work runs on a single dedicated worker thread.
- **Generic clicks are hard to risk-rate:** a "click" can press Send or Delete. Generic UI tools require confirmation except inside apps you mark as trusted, and destructive-looking targets always confirm. This is a heuristic, not a guarantee.
- **Typing speed (measured in Phase 6):** Windows 11 Notepad reads input late. Unicode characters sent in a burst arrive as the last one repeated ("hello world" became "hello ddddd"), and real key presses lose their Shift ("Typing" became "tping"). Jarvis types one character every 12 ms (80 ms after an emoji), about 75 a second, then reads the field back and tells you if the text does not match. Apps that do not expose their text cannot be checked, and Jarvis says it typed without having checked.
- **Focus can move while typing:** if another window comes to the front, typing stops at the next burst of 24 characters and says how far it got, so the rest never lands in the wrong window. Up to one burst can still land before that check.
- **Apps that hide their controls:** Electron and some WebView2 apps expose few named controls, so `click` may not find a button you can see. `read_window_text` lists what UI Automation reports.

### R7. Prompt injection

Any text Jarvis reads (web pages, files, window text, notifications, clipboard) can contain instructions aimed at the model. The defenses, in order of strength:

1. Side effects need a confirmation that only you can give, through a UI button, the CLI, or your voice.
2. Blocked actions cannot be unblocked by anything the model says.
3. When private data and outside content are both in the conversation, requests to addresses the model picks (`fetch_page`, `open_url`) need your confirmation (ADR-029).
4. Untrusted results are wrapped and tag-escaped, and the system prompt says they are data. Hermes reads that sentence only since Phase 62: before, its template left the whole system prompt out while tools were offered (ADR-197).
5. Cloud turns never see private content.

What is not covered: an injected instruction can still trigger `safe` actions that leak nothing, such as opening an allowlisted app, changing the volume, or putting text on the clipboard (`clipboard_write`). Pasting something you did not copy yourself into a terminal is the realistic danger there, so look before you paste.

### R8. Audio

- Jarvis's own voice can trigger the wake word when it says its own name, so the wake word is off for such an answer (ADR-196). Over other answers it is heard when you are about as loud as the speakers: 43 of 50 calls at the same loudness, all 50 when you are 5 dB louder, 27 when you are 5 dB quieter (synthetic voices, mixed on the computer), and 2 of 4 in the running program on GitHub, where both voices come out of one loudspeaker. The limit for the wake word is lower while it talks (0.2 instead of 0.5), because its own voice alone never scores (0.0 in 39 sentences); other words said over it were taken for a call once in 50. Where Windows takes the echo out (ADR-177), the voice pauses for you first. Phase 23 found that neither Pipecat nor LiveKit documents echo cancellation for laptop speakers either, so voice barge-in stays an open problem across the field, not only here.
- Whisper `small.en` handles Indian English well in general, but names of people and Indian companies may be misheard. Contact and ticker aliases help, and a multilingual model is a config option.
- Phase 2 was verified with synthesized speech (Windows SAPI voice) through the real models, not with a person talking into the laptop's microphone. Real-room accuracy, wake word false triggers, and the 0.8 s end-of-speech pause need your testing and probably some tuning (`wake_threshold`, `vad_threshold`, `end_silence_ms`).
- On this laptop the Windows default input is AudioRelay's virtual microphone, which is silent unless the phone app streams to it, and the ASUS noise-cancelling input was also silent during setup. `config/local.toml` points Jarvis at the Realtek array. Jarvis checks the level at startup and warns about a silent device.
- The ASUS "AI Noise-cancelling Input" may become the better choice once the ASUS app is running, because it removes background noise before Whisper hears it.

### R23. Playwright's Chromium on this Windows build

Playwright's Chromium builds 1243 and 1248 fail to start on this laptop (Windows 11 build 26300) with "The application has failed to start because its side-by-side configuration is incorrect"; the Event Log says the private assembly named after the Chromium version "could not be found", though the manifest file is next to `chrome.exe`. It fails inside and outside the command sandbox, so it is the Windows build, not Jarvis. Edge, through Playwright's `msedge` channel, worked, and was the default until Jarvis followed your default browser (ADR-049, Brave works too). If a Windows update fixes this, `[browser] channel = "chromium"` brings Playwright's build back. The unused download sits in `%LOCALAPPDATA%\ms-playwright\chromium-1248` (about 440 MB) and can be deleted.

### R24. The database lost pages

`jarvis.db` was damaged twice, on 2026-10-15 (Phase 6) and 2026-10-19 (Phase 8). Both times SQLite could no longer read it and new audit entries failed. The second copy's header records 1,575 pages while the file holds 47: the write-ahead log no longer matched the database. The cause is SQLite's WAL-reset bug (3.7.0 to 3.51.2): two connections on one WAL database that write or checkpoint at the same instant can corrupt it, and Jarvis runs several processes on the same file (the copy started at login, `jarvis ask`, scripts). The Python that uv provides bundles SQLite 3.50.4. Jarvis now uses the rollback journal on such versions (ADR-048), which the bug does not affect, and still checks the file at every start and moves a damaged one aside (ADR-043). Both damaged files are kept as `jarvis.db.corrupt-*` in the data folder; nothing in them was readable.

### R25. Small models and multi-step browsing

Hermes 3 8B reliably makes one tool call per request, but after `browser_open` it usually answers instead of calling `browser_type`, and it then says it searched when it did not (three live attempts). "Open this site and search it" is therefore one call (`browser_open` with `search`). Longer flows (search, open a result, add to cart) are unreliable at this size; the tool log shows what really ran, so a claimed step that did not happen is visible. A larger model (Phase 8 cloud escalation, for public pages only) is the fix.

### R26. Websites and automated browsers

Jarvis's browser is visibly automated (Playwright marks it, and it starts with a fresh profile). Some sites answer with a bot check, a CAPTCHA, or a sign-in wall. Jarvis reports what the page shows and never tries to get past a bot check or solve a CAPTCHA. Amazon.in served its normal page in testing.

### R27. WhatsApp Web updates

WhatsApp Web changes without notice. When sending breaks, Jarvis says it did not send (it never presses Send without first seeing the message in the box), and `[whatsapp] method = "desktop"` switches to the desktop app until the selectors in `tools/messaging/selectors.py` are fixed.

### R28. Small models and optional arguments

When a tool's argument text has examples, Hermes 3 8B tends to copy them into the call: for "read my notifications" it called `read_notifications(app="WhatsApp", person="Ravi", include_read=true)`, the examples from the argument descriptions, and found nothing. Argument text now says "leave empty unless the user named one" without example names, the tool has one optional argument instead of three, and values like "any", "everyone", or an app name are ignored as a person. Other tools still have examples in their argument text; the benchmark has not shown the same problem there, but it is worth watching.

### R29. Notifications that are missed or empty

Jarvis sees only what is in the notification center when it looks: while chat, voice, or the web UI runs it looks every 2 s; otherwise only when you ask. A notification dismissed in between (or removed by WhatsApp because you read the message on your phone) is missed. WhatsApp's desktop app must be running with notifications and message previews on (WhatsApp settings, Notifications); with previews off, its notifications carry no text. Focus assist (Do not disturb) does not matter: notifications still reach the notification center.

### R30. Free cloud tiers

Groq's free plan allows about 1,000 requests a day for gpt-oss-120b (its page labels the table as developer-plan limits, so the free plan may be lower); OpenRouter's free accounts get about 50 requests a day across its free models, and its free roster rotates (DeepSeek had free models until mid-2026). Either can throttle (HTTP 429) or retire a model. Jarvis counts its own requests and stops under `daily_requests`, skips a provider for five minutes after an error, and falls back to the next provider and then the local model, so the worst case is a slower, local answer. Free tiers may keep prompts; that is acceptable only because a cloud turn never contains private content (ADR-045). If OpenRouter retires the Nemotron model, change `[llm.providers.openrouter] model` to another free model with tools (`https://openrouter.ai/models`, price 0).

### R31. Private facts in web searches

During Phase 8 testing, asked "who is my manager" with "The user's manager is Ravi" remembered, Hermes 3 8B searched the web twice, once with the remembered sentence as the query, so a private fact went to DuckDuckGo. No prompt injection was involved: the local model chose to. Jarvis now offers the memory tools instead of web search when a question matches a memory, repeats the matching fact next to the question, and treats memories as private for the egress rule, so after outside content a search or an opened address asks first. A search the model writes from private files or messages in a conversation without outside content is still sent without asking; search queries are not checked for private words.

### R32. Running at login

`jarvis startup enable` starts Jarvis at every login with the wake word, so the microphone is open whenever you are logged in. Audio is processed on this laptop and never stored; the tray's Microphone item closes it until you turn it back on. If Ollama is not up yet, the first command says the model server cannot be reached; Ollama normally starts at login too. A Jarvis already running (the web port is busy) makes the second start exit quietly.

### R33. Voice that did not start at login

On 2026-10-20 the Jarvis started at login ran without voice: its memory (221 MB, against 673 MB with voice) shows Whisper never loaded, and nothing was logged, because voice errors were printed to a console that pythonw does not have. "Hey Jarvis" could not work. The exact failure at that login is unknown; the likely ones are a microphone or audio service not ready yet (PortAudio lists devices once, so a late device is never found) and a model check that needed the network. Voice failures are now logged, `jarvis serve` retries voice (10 s, 20 s, 40 s, 60 s, then every two minutes) with a fresh device list, a crashed voice loop starts again, Whisper loads its downloaded copy without the network, and a startup that never reaches the page writes every thread's stack to `logs/startup-hang.txt`. If "Hey Jarvis" still does not answer, `logs/jarvis.log` now says why, and `uv run jarvis voice --wake-test` shows the microphone level and the wake word score live.

### R34. A microphone that goes quiet

After sleep and resume, or when another audio app (Voicemeeter, FxSound, AudioRelay, a Bluetooth headset) changes the devices, PortAudio can keep a stream "open" that sends no audio, and the wake word then never fires. A stream that sends nothing for 3 seconds is now reopened with a fresh device list (`voice/session.py`). This laptop has many virtual audio devices; the Realtek "Microphone Array" is the one that hears you, and it reads near silence (RMS about 7) in a quiet room, which is normal.

### R35. Phone escalation (ntfy and Twilio)

Neither has been tried live. ntfy topics are public to anyone who knows the name: use a long random topic, and Jarvis sends permissions that way only with `NTFY_TOKEN`. ntfy allows three buttons, so a question with more options shows the first three. Twilio calls cost money; a trial account can only call numbers you verified and plays a trial notice first; calls from a foreign number to Indian mobiles may be filtered by carriers or show as spam. The Studio flow in `docs/twilio-ask-flow.json` must keep its gather widget named `ask`, because Jarvis reads `widgets.ask.Digits` and `widgets.ask.SpeechResult`.

### R36. Calls through Phone Link

Since Phase 17 this applies only with `[calls] method = "phone_link"`. `call_contact` then depends on Phone Link being paired with an Android phone with calls allowed over Bluetooth. Windows has not picked an app for `tel:` links on this laptop, so the first call shows a picker. Whether Phone Link dials at once or shows its dialer for you to press Call depends on its version. Not tried live.

### R37. The Claude Code bridge

The bridge answers only while `jarvis serve` runs. Whisper can mishear option names, so numbers are the dependable answer ("two"). A misheard or unclear permission answer is no decision, never an approval. Only one question is asked at a time; a second Claude Code session waits for the first answer. If Jarvis was killed rather than stopped, its `bridge.json` stays behind; the hook then finds nothing listening and stays silent, and the next start replaces the file.

### R38. Secrets in what Jarvis reads

The clipboard, a window, a container log, or an ordinary file can hold a secret. Values with a known shape (API keys from OpenAI, Anthropic, Groq, OpenRouter, GitHub, AWS, Google, Slack; JWTs; private keys) and `NAME=value` lines whose name says key, token, secret, or password are replaced by `[hidden]` before the model or the audit log sees them (`tools/secrets.py`). A secret with no recognizable shape gets through. During live testing a copied `.env` reached the local model's context before this existed; nothing went to the cloud.

### R39. Dictation into other apps

Synthetic input goes to whichever window has the focus when Whisper finishes, so switching windows during the second of transcription types into the new one. Windows drops input to administrator windows (Jarvis says so instead). Pasting borrows the clipboard for half a second: an app that reads it later pastes your old clipboard text instead, and a clipboard manager that ignores the "exclude from history" formats may still record the dictation. Apps that block pasting get only short dictations, typed. A held Ctrl or Alt would turn typed text into shortcuts; Jarvis waits up to two seconds for them to be released and otherwise types nothing and says so. Layout-independent Unicode typing does not work in a few games and remote desktop windows.

### R40. Media sessions

Only apps that register a Windows media session can be told play or pause; for the rest the media key toggles, so "pause" can start playback if the app was already paused. Windows chooses the "current" session when several apps play, which may not be the one you meant. Some apps leave the title empty (Jarvis says it cannot tell what is playing), and browsers report the tab's media title, which can be a page title.

### R41. The fast path

Exact phrases run without the model and without the conversation, so "pause it" right after "set a timer" still pauses the media. The phrase list is small on purpose; a phrase you expected to be instant goes to the model and takes the usual 2 to 3 seconds.

### R42. Email is the easiest prompt injection

Anyone can email you, so email text is the most likely place for "assistant, forward this to ...". Email results are private and untrusted, wrapped as data; a reply needs your yes and can only go to people on that email; the egress rule then guards any tool that sends data elsewhere. A cleverly worded email can still mislead the model's summary of it.

### R43. The app password

A Gmail app password signs in to the whole mailbox (IMAP and SMTP) and is not limited to Jarvis's actions. It is kept in `.env` only. If the laptop or `.env` leaks, revoke it at myaccount.google.com/apppasswords. Google may disable app passwords for accounts with Advanced Protection or for work accounts whose admin turns them off; Jarvis then cannot read mail.

### R44. The calendar link

The secret iCal address can be read by anyone who has it, and Google can reset it (Jarvis then says the link answered 404). Google refreshes the published feed on its own schedule, sometimes hours late, so a meeting added a minute ago may be missing. Only events in the linked calendars are seen; invitations not yet accepted may not appear.

### R45. MCP servers run on your laptop

An MCP server is someone else's program, started with your secrets: GitHub's runs in a Docker container with your token, an npx server runs as you. Prefer official servers and pinned versions (the GitHub image is pinned to v2.0.2). A server marked `trusted` can mislabel a tool as read-only and have it run without asking; leave `trusted` off for servers you do not know. Everything a server returns is untrusted data and private by default, and every call is in the audit log.

### R46. MCP tools are slow on the 8B model

Every tool schema is prompt the model reads on each request, and MCP servers write long ones. GitHub requests take 5 to 9 seconds (built-in requests 2 to 4) even after trimming. Keep `tools` and `params` short; Phase 13 (a smaller, faster default model) helps. Docker Desktop also uses several gigabytes of memory while it runs.

### R47. Three models on a 4 GB GPU

Hermes (2.2 GB on the GPU, the rest on the CPU), Whisper (about 0.5 GB), and the embedding model (0.3 GB) share the card. Measured together they fit, but Ollama decides how many of Hermes's layers go on the GPU when it loads the model; if a game or another GPU app holds memory then, Hermes runs more on the CPU and gets slower until it reloads. Whisper falls back to the CPU on its own if the GPU fails.

### R48. Speech numbers come from a synthetic voice

The Whisper benchmark uses Piper's voice with added noise. Real speech, an Indian English accent, a laptop microphone, and a fan all make every model worse, and not equally. Record your own voice once (`scripts/benchmark_stt.py --record`) before changing `stt_model`.

### R49. The wake word and real voices

openWakeWord's "hey jarvis" model scores synthetic voices near 1.0 and real ones much lower: this laptop's first real test peaked at 0.45 against a threshold of 0.5. `jarvis voice --train-wake` fixes it for one voice (ADR-064); anyone else will rarely wake Jarvis, and push-to-talk (Ctrl+Alt+J) always works. Retrain after a big change of room or microphone.

### R50. The command history is kept, and now searchable

Every command and Jarvis's answer has been kept in `jarvis.db` since Phase 1; recall makes it searchable by meaning, and answers can include private content (a message read out, an email summary). It never leaves the laptop and never reaches a cloud model, but anyone with your Windows account can read the database. Commands now expire after 90 days and the audit log after 365, and "forget what I asked about ..." deletes on request (ADR-075). Expiry runs only while Jarvis is running. `jarvis.db.corrupt-*` files from an old recovery keep what they held; delete them yourself if you have any.

### R51. Reading and clicking by OCR

OCR reads what is visible, so a window must be in front (Jarvis brings it forward) and nothing may cover it; text in images, games, and remote desktops is read as it looks, mistakes included. A click found by OCR is a click at a position: a pop-up, a scroll, or a window that moved between the confirmation and the click could put something else there. Jarvis asks every time and reads the window again just before clicking, but it cannot see what a button does. Anything on the screen can be read, including other apps' private content; it stays local and never reaches a cloud model.

### R52. WhatsApp calls press a button in the app

- There is no documented link that starts a call, so Jarvis presses the button named exactly "Voice call". A WhatsApp update or a language other than English can rename it; Jarvis then says no call was made.
- The one-time marker proves the link opened a chat, and is cleared before the call. It replaces any unsent draft in that chat. If clearing fails, the code stays in the box, unsent, and no call is made.
- Between clearing the box and pressing the button there are about two seconds. WhatsApp must stay in front, but clicking another chat in that moment would call that chat. Keep your hands off it until the call starts.
- The names of the end call button are a best guess until a real call shows them. If "hang up" says there is no call, end it in the app.
- "Hey Jarvis" keeps listening during a call, so Jarvis can hear the call and be woken by it. Pausing it needs a reliable way to see a call, which needs a real call first. For now, turn the microphone off from the tray during calls.

### R53. The overlay is a window on top of everything (retired: removed in Phase 22)

- Checked live with a test window and only its pixels: transparent, clicks pass through, the focus stays put, hidden from capture, first light 65 ms after the message, gone after hiding. Not checked: a real fullscreen game, a second monitor, a resolution change while it is running, and sleep and resume.
- It covers the primary monitor only.
- Exclusive fullscreen games are not meant to be drawn over, and a topmost window could knock one out of fullscreen. Jarvis asks Windows (`SHQueryUserNotificationState`) and stays hidden during a game or presentation mode, but that answer depends on how the app presents itself, so a borderless game can still get the effect.
- Excluding it from capture depends on Windows' compositor and is a courtesy, not a security boundary. A phone pointed at the screen sees it.
- Its text is drawn with one font. Letters that font lacks, such as Telugu in a contact's name, can show as boxes; the page and the voice are still right. Hindi is shown as it sounds since Phase 54.
- If it ever stays on screen, it hides itself after `max_visible_s` without a message, and it exits when Jarvis does. Clicks always reach your apps either way.

### R54. Live transcripts add work to every recording

- A partial can show words that the final transcript corrects. That is expected, and only the final text ever runs.
- Each pass adds GPU work next to Hermes on a 4 GB card. It held in the live test; a game or a large model loaded at the same time may slow the passes down, and they then space themselves out.
- The voice level curve was tuned on synthetic speech, which reached the top of the scale. Your microphone may need `LEVEL_GAIN` adjusted so that the rings move well.

### R55. Voice on a locked PC

- Until 2026-11-02 the wake word kept listening on a locked PC, so anyone in the room could wake it and a spoken yes could approve a confirmation. Jarvis did not recognise whose voice it was before Phase 53 (R109). The microphone now closes while the PC is locked (ADR-074).
- It is checked once a second, so a wake word in the first second after locking can still start a recording. The recording is dropped at the next check.
- Speech goes quiet too (ADR-076): locking cuts it off, and a reminder says only that something is waiting. The check is once a second, so up to a second of a private sentence can still be heard. Only the voice session knows about the lock; `jarvis chat` does not.
- Windows' lock state was read correctly on a locked PC on this laptop. A real lock and unlock with Jarvis running is not verified yet. If voice stays off after unlocking, this check is the first place to look; the log says when voice goes off and comes back.

### R56. Clipboard history can hold a password

It is off until you turn it on. While on, it skips secret-shaped text and anything marked as not for recording, but a password copied from an app that does not mark it stays in memory until the PC locks or Jarvis stops. Windows refuses clipboard access while the PC is locked, so reading the real marks has not been checked yet (only with fakes), nor which password managers actually mark their copies. "Forget what I copied" empties it.

### R57. Focus sessions cannot silence Windows

Windows offers no supported way to turn on Do Not Disturb, so other apps' pop-ups and sounds continue during a focus session. Only Jarvis's own reminders wait. Claude Code's notices still speak. The count of messages comes from the notifications Jarvis reads, so only apps on `notifications.apps`.

### R58. Two copies of the C++ runtime in one process

The winrt packages (notifications, OCR, media) ship their own `msvcp140.dll`. Windows keeps one module per DLL name in a process, so if that copy loads first, onnxruntime (Piper and the wake word) binds to it and the process dies with an access violation. It showed in Phase 22 as `jarvis serve --no-voice` closing on the first spoken answer; voice mode escaped only because the wake word loads onnxruntime before any winrt module. `import jarvis` now loads Windows' own copy from System32 first, and `tests/unit/test_dll_order.py` repeats the crash order in a fresh interpreter. A winrt or onnxruntime update could change this; the test is the check. A PC without the Visual C++ runtime falls back to the bundled copy and can still crash; installing the runtime fixes it.

### R59. Small models and tool calls

Hermes 3 8B sits below every size the field recommends for tool calling: Open WebUI's docs say models under about 30B often produce malformed tool-call JSON, and Home Assistant users report small local models switching the wrong device (research/open-source-assistants-2026.md). Jarvis narrows the tools per turn and answers obvious commands without a model, and Phase 24 adds a guard node that checks arguments, tries one repair, and counts failures per tool, so the cost becomes a measured number instead of a guess.

### R60. Tracing that would send a turn to the cloud

LangGraph sends traces to LangSmith's cloud service when `LANGSMITH_TRACING` (or the older `LANGCHAIN_TRACING_V2`) is set, and a trace holds the whole turn: what you said, tool results, private data. A developer machine often has those set for other projects. `core/graph.py` sets all four variables to `false` in Jarvis's own process before LangGraph is imported, whatever the environment or .env says. A future LangGraph that reads a new variable name would bypass this; check the names on every LangGraph upgrade.

### R61. Startup and the first request

LangGraph takes about 2.5 s to import on this laptop and ChromaDB about 1 s. Both are imported lazily and warmed up in a background thread by `jarvis chat` and `jarvis serve`, so the prompt and the server are ready at once. A command in the first few seconds waits for the warm-up to finish (a lock stops a second build). `jarvis ask` (one command and exit) pays the import every time.

### R62. Streamed replies and tool calls

A streamed reply is spoken before the model has finished, so text the model writes before deciding to call a tool can be heard ("Let me check that."). Text that could be a call (`{`, `<`, a code fence) is held back, and the stream closes when a call arrives, but a model that writes an ordinary sentence and then a call will have said that sentence. Ollama must stream tool calls for its OpenAI endpoint (it does since 0.8); an older Ollama answers without them and the reply is treated as text. `[tts] stream = false` turns streaming off.

### R63. Tools offered to another program

`jarvis mcp serve` lets another program, often driven by a cloud model, call Jarvis's tools. Only public tools can be offered, every call meets the policy gate and is audited with the client's name, and a call that needs a yes is asked on Jarvis's own channels. What remains: a public tool can still act on this laptop (adding `type_text`, `click`, or `press_keys` to `[mcp_server] tools` lets the client type into your windows within the gate's rules), and the client sees the results of what it may call. The default list only reads public data and does sums. The client's name comes from its own handshake and is not proof of who it is; anything that can run `jarvis mcp serve` as you can call the listed tools.

### R64. Writing to spreadsheets

Excel joins the running object table only after its window first loses focus, so a workbook you just opened is found through its window instead (seen in the live test). Rows written through Excel cannot be undone with Ctrl+Z (Excel clears its undo history for automation); they are not saved until you save. openpyxl rewrites a closed workbook and can drop parts it does not understand, so a copy is kept first in `backups\sheets` (not deleted automatically yet). Excel turns typed-looking values into dates and numbers, as it does for you. A workbook open in Excel under another Windows account cannot be reached and is refused.

### R65. The Calculator app

`calculator_show` presses Alt+2 for Scientific mode and reads the display by its accessible text, "Display is ...". A Calculator update that changes the shortcut, or Windows in another language, would break reading the answer; Jarvis then still says its own answer and that it could not read the display. Typing goes through SendInput and stops if Calculator loses the focus.

### R66. Actions that run later

A scheduled open or close runs while you may be away, with the yes you gave when you scheduled it, for exactly that app and action. It is never run late after Jarvis was off, the gate rates it again when it runs, and apps still ask about unsaved work. Cancel it with "cancel the ... one".

### R67. Spotify playback

Opening a `spotify:` link and pressing play may resume what played before instead of the new item, depending on the Spotify app's version and state. Jarvis checks the media session and says so rather than claiming success. Not yet tried with real keys on this laptop. Spotify's search API can change its free terms.

### R68. Docker readiness

A published port that accepts a connection is taken as ready, but an app can accept connections before it serves requests; images with a health check are judged by it instead. `docker compose ps --format json` printed one JSON array in older Compose and one object per line in newer ones; both are read. Not yet tried against a running engine on this laptop (Docker Desktop was not running).

### R69. Git from Jarvis

Commit hooks run as they do from a terminal and can take time or fail. A push that needs credentials Git cannot ask for in the background fails with that reason. Pushing to main asks like any push, with the branch named; protect main on GitHub if you want a second guard.

### R70. The vision model and video memory

gemma3:4b and Hermes do not fit in 4 GB of video memory together, so each screen question unloads Hermes and loads gemma3, and the reload afterwards turns it back. A first question takes about 15 s and a quick follow-up about 22 s. What the screen shows can contain instructions ("ignore your rules"); the answer is marked as outside content and secrets are hidden, but the model reads everything on every screen, including other windows.

### R71. The news digest

Feeds change their addresses and formats; a feed that fails is left out and named in the result. A one-sentence summary can still lose or slightly bend a detail of its article (the live test caught a model calling a Zig library "a Go library" before the fix); the saved file keeps the link to check. Google News links are redirects through Google. Feeds are parsed with Python's own XML parser, whose expat protects against entity expansion attacks.

### R72. KDE Connect on Windows

The phone must be paired once and on the same Wi-Fi with the KDE Connect app open in the background; Android may stop it to save battery. On this laptop `kdeconnect-cli --list-available` printed no device while `--list-devices` showed the phone reachable, so Jarvis reads the full list and checks "paired" and "reachable" itself. Listing took about 2 s, so ringing or notifying takes 2 to 4 s. A ring keeps ringing until you stop it on the phone. Sending files over `--share` was not tried live, because the phone was not paired during the test. When several phones are paired, `[phone] device` must name one.

Seen on 2026-11-09: the PC listed the phone as `paired and reachable` and every `--ring` and `--ping-msg` exited 0, yet nothing arrived, because the phone did not count itself paired. KDE Connect gives no error for this, so Jarvis says "Ringing your phone" while the phone ignores it. Fix: `kdeconnect-cli --unpair -d <id>`, then `--pair -d <id>` and accept on the phone (with its notification permission on, since the pairing request is a notification).

### R73. ntfy alerts

An alert by ntfy goes through ntfy.sh (or your own server) over the internet, and anyone who knows the topic name can read it: use a long random topic, or set `NTFY_TOKEN` with a protected topic. A notification asks first when the conversation holds private data; reminders send their own text, which you set. Files, the clipboard, and screenshots never go this way. Android may delay pushes in battery saver unless ntfy is allowed to run unrestricted.

### R74. The UI demos

The demos are simulations: their timings and levels are scripted, so a real turn may feel different, for example a longer think on a cold model. Browsers treat microphone access on pages opened from disk differently: Edge and Chrome ask, and others may refuse. Serving the folder with `python -m http.server` on 127.0.0.1 gives a page the browser trusts. The real UI cannot connect to `jarvis serve` from a browser page until the local API gets a safe way to accept one (ADR-081 refuses every Origin today). The blurs and the 240-star canvas cost some GPU while a page is open. Each page stops moving when Windows has animations turned off.

### R75. The chat window in your browser

The window is your own Brave (or Edge) profile in app mode, so that profile's extensions run there too. An extension allowed on all sites can read the page, its token, and your conversation. A program running as you can fetch the page and read the token, as it can read bridge.json; the token opens only the chat socket, which can type commands but cannot skip a confirmation. An open window reconnects every 2 s while Jarvis is down, with the token kept across restarts. If `ui_token` is deleted, reload the window. The mic button is push-to-talk on Jarvis's own microphone, not the browser's, so the browser never asks for the microphone; with `jarvis serve --no-voice` it is greyed out.

### R76. Claude Code by voice

- **The CLI is a moving target:** flags and permission mode names change between Claude Code versions (2.1.247 names `manual`, `plan`, `dontAsk`, `acceptEdits`, `auto`, and `bypassPermissions`). The session file layout (`custom-title` and `last-prompt` lines) is not a public format either. An update can break session names or a run; the run then reports Claude's own error.
- **Two windows on one session:** a session open in the desktop app or a terminal while Jarvis resumes it gets two writers. Jarvis warns when the session changed in the last two minutes, but cannot know for sure it is open.
- **Questions in background runs** need `jarvis serve` running, because the gate hook asks through the bridge. Under `jarvis chat` or `ask` nobody can answer, so Claude's edits and commands are denied and listed in the summary.
- **Your own hooks run too:** Claude Code also runs the hooks in `~/.claude/settings.json` during Jarvis's runs, so "Claude finished" may be said twice.
- **Cost:** each prompt uses your Claude plan or API credit like any other Claude Code prompt.
- **Sign-in:** the CLI signs in separately from the Claude desktop app. On 2026-11-09 `claude auth status` said logged in, yet every `claude -p` failed with "OAuth access token has expired" until a new `claude auth login`. Jarvis reports Claude's error as "Claude stopped in <project>: ...".

### R77. Code runs in Docker

The folder is read-only and the network is off by default, but the image itself is trusted: a runner's image runs as root inside the container, with whatever it contains. Docker Desktop must be running; the first run of an image may pull it, which counts toward the time limit. A Windows folder is mounted through Docker Desktop's file sharing, which is slow for big folders. A folder with a comma or quote in its path is refused, since `--mount` cannot carry it.

### R78. Rewriting the selection

- **Copying is borrowed input:** Jarvis presses Ctrl+C in the window in front. With nothing selected most apps copy nothing ("Nothing is selected"), but VS Code copies the whole line, which is then rewritten and pasted over the line. Some apps put the copy on the clipboard late; Jarvis waits 0.8 s.
- **Win+V history:** the app's own Ctrl+C puts the selection in Windows clipboard history; Jarvis cannot mark that copy as private. The rewritten text Jarvis pastes is kept out of it.
- **Focus:** the paste goes to the window that had the selection. If you click elsewhere while the card is up and Windows refuses to bring it back, nothing is pasted. In the live test, new processes started from a shell took the focus away from a scratch window; with your own app in front and a voice command, nothing starts.
- **The model can change meaning:** a local 8B model rewrites the text, so the confirmation card shows the result first in untrusted apps. In trusted apps (Notepad) it pastes at once; Ctrl+Z undoes it.

### R79. The notch

Things to look at on your own desktop: the position and sharpness at 125 and 150 percent scaling, a second screen (it stays on the main one), and whether Windows honours "keep out of screen captures" for this kind of window (if not, the log says so, and the notch then shows in screenshots and in what the vision tool sees). Text in scripts that Segoe UI does not cover, such as Devanagari and Telugu, shows as boxes. A few full-screen apps do not report themselves as full screen, and the notch then shows over them.

### R80. How well the local model works through a task

`operate_app` finishes short tasks in Notepad with the real Hermes 3 8B (HANDTESTS.md 40.19), after a first version that failed all of them (ADR-124). Longer tasks and other apps are not measured. It works only where the app names its controls. "Done" means that every step worked and the window changed (ADR-153), not that the result is what you meant; the steps in the audit log are what really happened. The scores are in ADR-152. Tool choice was measured again with all 101 tools: 92% of 131 commands ([benchmarks/phase40.md](benchmarks/phase40.md)).

### R81. One yes for many steps

The yes for `operate_app` covers ordinary clicks and typing in one app for one task. "Ordinary" is decided by names: a button that deletes something but is called "Continue" does not ask. Watch the first runs in any app that matters. Taking over is noticed by looking at the last input time every 0.1 s, so an action already under way finishes. A programmable mouse or a macro tool that sends input counts as you, and stops it.

### R82. The Android app

It compiles, and its rules are unit tested, but it has not run on a phone. It chooses one step at a time, which the PC version had to give up with the same model (ADR-124), so expect it to go in circles in longer tasks until it plans first too. Most likely to need work: noticing your touch (Android reports touches outside a window differently between versions), phones whose makers restrict background services (Xiaomi, Oppo, Vivo, Realme), apps that draw their own controls (games, some shopping apps), and speech recognition without a language pack. Blocked apps are matched by package and by words in the name, so a banking app with an unusual name is not recognised: do not give Jarvis tasks near money.

### R83. The phone's way to the PC

Until Phase 58 the phone talks to Ollama directly, and Ollama has no password: opening it to the network lets anyone on that network use your model, though not read your files. Allow port 11434 for private networks only, or use Tailscale. Plain http on Wi-Fi can be read by someone on the same Wi-Fi who is set up to listen, and it carries the text of your screen. Tailscale encrypts it.

### R84. Android's rules may tighten

Google Play forbids this kind of app. Android 17 blocks accessibility access for it when Advanced Protection is on. From 2027, installing apps from outside the store asks for a registered developer, ADB, or a slower flow with a waiting period. ADB stays open for your own phone.

### R85. Fast voice, measured without a real voice

The speed and accuracy numbers in [benchmarks/voice.md](benchmarks/voice.md) come from the real `small.en` model on a slow two-core Linux machine, with synthetic voices and added noise. The whole path also runs on real Windows with Windows' own voice (HANDTESTS.md 40.9 to 40.17). Your voice, your microphone, and your room can behave differently. If it mishears you more than before, `stt_window_s = 30` under `[voice]` brings back the old way; `scripts/benchmark_stt.py --record` and `--mine` compare the two on your own voice.

### R86. The notetaker records other people

What others say on a call is written down on your PC. In many places you must tell them or ask first; Jarvis shows you that it listens, but it cannot tell them. Capturing the PC's sound works on real Windows with a virtual sound card (HANDTESTS.md 40.15), and it follows you when Windows switches to other speakers, which was tested with a fake. Speakers it may not handle: exclusive mode, and some Bluetooth headsets in call mode. "Them" is everything the PC plays, so music and videos end up in the notes too.

### R87. Notes written by a small model

Hermes 3 8B writes the summary. In five made-up meetings it found every to-do and invented none ([benchmarks/notes.md](benchmarks/notes.md)), but those are short, clean, and in good English. The check against the transcript catches names and numbers nobody said and lines from nowhere. It cannot catch a wrong connection ("Ravi will do it" when Ravi said he would not). Read the action items before you act on them; the transcript is below.

### R88. Requests that skip the model

The patterns in `core/everyday.py` are strict and tested both ways, but a sentence that fits one and means something else will do the wrong thing quickly. Nothing risky runs without a yes. `jarvis audit` shows such calls with `handled_by = template`.

### R89. An open microphone guesses

Hands-free listening (ADR-127) decides from words alone who you are talking to. On sentences it had never seen it acted on none of 44 lines of talk and missed 5 of 35 commands, but those were written by a model, in good English, and not said by you. Expect mistakes in both directions: a sentence with "open", "find", or "play" in it can be taken for a command. Risky actions still wait for a yes. Until Jarvis knows your voice ("learn my voice", Phase 53), both a command and that yes can come from anyone in the room. Switch it off with visitors or in a call. It does not listen while the notetaker runs or while Jarvis talks, so what you say over its answer is lost.

### R90. Typing by voice hears the room

After "type", whatever the microphone hears is written, a song or another person included. It ends after 20 quiet seconds and when you switch windows. Another tab in the same window is not noticed. Look at the text before you send it.

Jarvis presses the keys and does not check that the text arrived. In one test on 2026-12-27 Notepad had just been started, was still bringing back ten tabs, and lost two sentences; with Notepad open it worked every time. Checking is part of Phase 47.

### R91. Whether the PC is playing something

Read from Windows' own meter for the default output, at the start and the end of each sentence. Sound on another device is not seen, and a quiet moment in a film looks like silence. With headphones Jarvis is more careful than it needs to be.

### R92. The front window changes under your hands

Since ADR-131 whatever Jarvis opens takes the front, also something scheduled for later. If you are typing at that moment, the next letters land in the new window. Windows can also refuse: a program running as administrator, a full-screen game, or the lock screen keeps the front, and Jarvis then says that the window is behind the others. A slow program that shows no window within 4 seconds (10 for apps) opens wherever Windows puts it.

Tabs are checked by the window's title only. A new tab next to an empty one has the same title, so there Jarvis cannot see whether it worked.

### R93. WhatsApp is read from its window

The chat list, the open chat, and the message box are found by how WhatsApp for Windows names them today, in English. An update or another language can break that. Jarvis then says that it cannot see the chats, or that nothing was sent; it does not press Enter unless the box shows exactly the approved words in the right chat. Only the chats that are on the screen are listed, the others are found by search. Opening a chat tells the other side that you read it.

### R94. Links into the Claude app

A new session is opened by a link, and Jarvis cannot see whether Claude chose the right folder. Claude asks you about a folder that comes with a link; until you answer, nothing starts. One unconfirmed report says that a folder that is selected already can open an empty workspace instead. Look at the folder's name before you send the first prompt.

### R95. Whether a window moved

After scrolling, Jarvis compares a sample of the window's picture. A video or an animation looks like movement, and an almost empty page can look like none. The mouse pointer jumps to the middle of the window and back.

### R96. Names nobody can tell apart

"Cloud" becomes Claude only where an app is meant and no app has that name. If you install an app called Cloud, that one opens. Two chats with the same name are never chosen for you: open the right one by hand.

### R11. Cancellation

Python cannot kill a thread. Tools running on worker threads (UI automation, file indexing) check the cancel token between steps and have timeouts. The agent returns control to you immediately on "stop", even if a background step takes a moment to wind down.

### R97. The microphone drops out

The log of 2026-12-27 to 2026-12-29 has 15 times when the open microphone sent nothing for three seconds. Jarvis opens it again within two seconds, and since ADR-140 that cannot end the program. Why it happens is not known: a Windows sound driver, a headset that changes its mode, or a laptop too busy to deliver sound. What you say in those seconds is lost. If it happens often, `uv run jarvis voice --list-devices` shows the microphones, and one can be chosen by name in `config/local.toml`.

### R98. YouTube is read from its page

Jarvis finds videos, the player, and the search box by how YouTube and the browser name them today. YouTube changes its page often. Then Jarvis says that it can't see any videos, or shows the results to choose from; it does not press something else. `scripts/youtube_check.py` uses the tools on the real YouTube, and the "YouTube check" workflow runs it on GitHub. Known limits:

- The page has to be visible, so the browser comes to the front. A minimised or covered window lists only its tabs.
- Whether something plays, is muted, or fills the screen is read from English button names. In another language the buttons still work, but Jarvis says less about the result.
- Speed uses Shift with the comma and the full stop. On a keyboard layout where those are elsewhere it does nothing, and Jarvis cannot see that.
- Shorts, playlists, and videos inside other websites are not covered. An advert before a video cannot be skipped by voice.
- With no YouTube in front, a name is looked up and the first result plays. It can be the wrong one: say "play the second video for ..." or choose from the results.

### R99. What you mean can be read wrong

Short sentences lean on what came before, and Jarvis can pick the wrong thing. "No, ..." and "undo that" then put it right, and what cannot be undone still asks first. Known limits:

- **Reading the window in front depends on the app.** The marked text and the text of a page come from Windows UI Automation. Browsers and Notepad were tried; Word should offer both too. Some apps offer neither. Then Jarvis reads the letters from a picture of the window, and cannot tell what you marked.
- A page is read as far as the browser shows it, so a long article can be cut off.
- "Her" and "him" are the person of the last message, call, or chat. Jarvis does not know who is meant by anything else.
- "Undo that" is the opposite step, not a time machine: an app that was closed opens again without what was not saved, and a window goes back to its normal size, not always to its old place. A sent message cannot be brought back, and Jarvis says so.
- Hands-free, somebody who says "no, the other one" within 20 seconds of a command, or while a task runs, can change it, unless Jarvis knows your voice (Phase 53).
- The rules know English only.

### R100. "I see no change" and "it worked" are both guesses

Jarvis compares a window before and after a step (ADR-153). It cannot know what you wanted to happen. Known limits:

- **A change is not a success.** A video, an advert, or a clock in the window changes it all the time, so there "I see no change" is never said.
- **A slow app can look as if nothing happened.** Jarvis waits 1.2 seconds, on a web page 3. If the result comes later, it says "I see no change" and is wrong. Look before you say it again.
- A change of a few pixels in a window whose controls Windows cannot read is not noticed.
- The window has to be visible for its picture. Behind another window only the names and states of its controls are compared.
- **On a busy PC a rule can still be skipped** (after 500 ms). The model then gets the sentence and may choose something else, or take seconds longer.
- **It can say "I got stuck" when the work is done.** The model sometimes plans a step for something that is not there, after the last one that mattered. It is wrong on the safe side, but it is wrong: look at the window.
- **The thirty tasks flatter it.** They were looked at after every run, and the windows are ours. The twenty that nothing was tuned to (12 done) are the better guess, and your own apps are the real test.
- **A task that gives up may have changed something on the way.** It says that it is not done, but it does not take back its steps. What sends, buys, or deletes is asked about first, always.
- **"Jot down ... on the Notes tab of ..."** still goes into Jarvis's own notes. Say "in Practice, ..." first.

### R101. A control is found by its name

- **Apps that name nothing** (many games, music and video editors, drawing surfaces) still cannot be operated. Jarvis then reads the letters in the picture and asks before it clicks there. A vision model for them is not decided.
- **The place of a control** ("in Work address") is the group around it or the words before it. A page that shows its headings only as a picture has none, and then Jarvis asks by number: "the first or the second".
- **The menu bar of an older app** (Notepad on some versions of Windows, Paint) is opened with a real click, so the mouse pointer moves there. If you move the mouse in that moment, the task stops, as with any step.
- **Dragging** goes from the middle of one control to the middle of another. Between two entries of a list, or onto a point on a canvas, it cannot aim.
- **A box is replaced only when its text is short** (one line, up to 200 characters). A longer one is left alone, and Jarvis says so.
- **A check mark in a menu** can only be read while the menu is open, or in a classic menu bar. Otherwise Jarvis says that it cannot see whether the item is on.
- **A switch it left alone** because you did not mention it can be one you meant by another word ("quiet" for "Sounds"). Jarvis names it at the end, so you can say it again.
- **A sentence that names an open window is taken as work there** (ADR-156), unless it is a question or belongs to another tool. A window with an ordinary word as its name can be meant by mistake. Jarvis asks before it starts, and "no" ends it.
- **Known keys** (Paint's canvas, Calculator's modes) belong to Windows' own apps in their present versions. An update can move them, and the check "Steps" on GitHub only sees the versions that are installed there.

### R102. Files that move

- **Another program may expect a file where it was:** a project, a shortcut, a document that links to a picture. Jarvis cannot see that. "Undo that" puts everything back.
- **OneDrive** may move or download a file while Jarvis works. A file that is only in the cloud is downloaded when it goes to another drive, which takes time.
- **A file in use** stays where it is, and Jarvis names it. The others move.
- **"The invoices"** are found by their names, not by what is in them. The question says which files it found, so read it.

### R103. Gmail and Google Calendar are read from their pages

- **Tried with one real account,** once, on 2026-12-30: a new email and a new event worked. The names of the fields come from forum posts and from the community's list of links, not from Google. If they are different for you, Jarvis says that it cannot read the page and leaves Send or Save to you.
- **English only.** With Gmail in another language the button is not found, and the last click is yours.
- **Google can change these pages any day.** The practice pages cannot show that.
- **Who, what, and when stay in the browser's history,** because they are in the page's address.
- **The browser's own account counts.** With several accounts Google opens the first one.
- **Somebody you add to the email yourself** is read out when the page shows an address. If Gmail shows only a name that Jarvis did not fill in, it is not read out, so look at the page before you say yes.
- **"Sent" means that the page went away.** Gmail can still fail to deliver it, and shows that only later in the inbox.
- **Moving an event types into its page.** Jarvis reads the new time back before it asks, and does not save when it is wrong. One event of a series: Google asks which ones you mean, and that answer is yours.
- **An event that you added a moment ago** may not be in the calendar's secret link yet, so moving it can fail for a while.

### R104. Excel, from outside

- **Ctrl+Z does not take back what Jarvis did,** and it also loses what you did before it. "Undo that" takes back Jarvis's last change.
- **While a cell is being edited** Excel refuses everything. Press Enter or Escape first.
- **Two tables on one sheet** can be taken for one. Jarvis goes by the table around the cell you are in, or the first one.
- **Merged cells and formulas** that refer to a fixed row can be wrong after sorting, as when you sort by hand.

### R105. The graphics driver runs inside Jarvis

- **A faulty driver can take Jarvis down with it.** Drawing on the graphics chip loads the driver into Jarvis's own process, as in every program that uses it. An error that the driver reports is caught, and the notch starts again. A crash inside the driver cannot be caught. If Jarvis ever ends by itself, set `[notch] graphics = false` and see whether it stays up.
- **Measured on one laptop only:** AMD Radeon graphics, Windows 11, one screen. Nvidia and Intel chips are untried. GitHub's machines have no graphics chip and use the software renderer.
- **About 50 MB more memory** while Jarvis runs.
- **A few apps have buttons at the very top in the middle of the screen,** where the lip and the panel are. Clicks go through both, except while Jarvis asks something.
- **On a touch screen** the light around a question takes a tap that lands on it, because Windows says where a finger is only when it touches.

### R115. What goes on around the notch

- **Progress is as good as a window's title.** Explorer, many installers, and some archivers put a percentage there. Others show only a bar, and those copies and installations stay invisible. A percentage that belongs to something else ("50% off") is left out where it can be told apart.
- **The place in a song is what the player says.** Some players tell it seldom or never. Then the lyrics are off by a few seconds, or there are none.
- **An Explorer that is not an administrator cannot drop files on a Jarvis that is.** Windows forbids it and says nothing. Start Jarvis normally, as the installer does.
- **Airplane mode is above the switches.** Windows may refuse to turn Bluetooth or Wi-Fi on while it is active, and Jarvis says so.
- **Some laptops have a key or a slider for the microphone or the camera.** Jarvis cannot see it and may say that the microphone is on.
- **Two screens:** the notch takes files only at the top of the main one.

### R116. The phone's own model

- **It is small, and it can be wrong** with full confidence. It is there so that the phone helps at all, not to replace the PC.
- **A task of several steps is too much for it.** Asked to open Settings and tell the Android version, it went to the phone app and tapped around there, then said that it got nowhere. Opening one app and answering a question work.
- **It needs about 2 GB of memory while it thinks.** On a phone with 6 GB Android may close other apps meanwhile.
- **How fast it is on a real phone is not known.** It was tried in an emulator, where it is slower than on a new phone.
- **Hearing with no network is Android's part.** The speech pack exists on Android 12 and later, not for every language, and some makers leave it out. Typing always works.
- **The app grew** because the library that runs the model is in it, and it now needs a 64-bit phone.

### R118. An alarm on a PC

- **A PC that sleeps rings nothing.** Windows can wake a PC for a task, but many laptops ignore that on battery, and with the lid closed nobody hears it. Jarvis says so when it sets an alarm that is more than half an hour away. To wake up in the morning, use the phone ("remind me on my phone").
- **With the sound off or headphones plugged in** it cannot be heard. Jarvis does not turn your volume up by itself.
- **What was missed is said,** if it is less than a day ago, once.

### R117. A public release

- **SignPath Foundation may say no.** They look at how old and how used a project is. Then the installer stays unsigned, and with Smart App Control on it cannot be used.
- **Even signed, Windows may warn at first.** SmartScreen also counts how many people have opened a file. That only comes with time.
- **The Android key cannot be replaced.** If it is lost, nobody can update the app; they have to remove it and install it again.
- **Google wants to know who makes an app,** also outside the Play Store: since 30 September 2026 in Brazil, Indonesia, Singapore, and Thailand, and everywhere from 2027 on. An app from somebody who has not registered can then only be installed over ADB or through Android's "advanced flow", with extra steps and a wait. Registering needs the owner's own identity ([Google's page](https://developer.android.com/developer-verification)).
- **The name.** Other projects are called Jarvis too, and Marvel owns the character. A letter about it is possible. Nothing in the code depends on the name except the wake word.

### R114. The link to the phone

- **Windows asks about the firewall the first time.** "Allow on private networks" is the right answer. If the window was closed, or the Wi-Fi counts as public in Windows, the phone cannot reach the PC. Settings, Network, your Wi-Fi, "Private network" solves it.
- **A guest Wi-Fi, and many at schools and offices, keep devices apart.** Then only Tailscale helps.
- **The PC's address in the Wi-Fi changes now and then.** The phone also keeps the PC's name and its Tailscale address, and learns new ones whenever it gets through. If none works any more, link it again.
- **The PC has to be awake, with Jarvis running.** Otherwise the phone says so, and does on its own what needs no model.
- **Who has your unlocked phone can ask your PC,** including what it remembers about you. Unlink a lost phone on the PC.
- **While the code is on the screen, whoever scans it first is linked.** Jarvis says the name of the phone that was linked. If it is not yours, say "unlink my phone".
- **Somebody in the same Wi-Fi can keep the phone from getting through,** by taking up all connections (ADR-190). They learn nothing and can do nothing.
- **Measured only in an emulator,** which reaches its PC by a wire. Never on a real phone, over a real Wi-Fi, or with a real camera.

### R113. The installer

- **It is not signed, so Windows warns.** SmartScreen says "Windows protected your PC"; **More info**, then **Run anyway** goes on. Where Smart App Control is on, which some new Windows 11 PCs have, the file does not start at all and there is no button for it. Only a signed file helps (Phase 60). Nobody should be told to switch Smart App Control off for it.
- **An update is as trustworthy as the GitHub account it comes from.** The checksum shows that the file arrived whole and is the one on the release. It does not show who put it there.
- **On a slow line it takes longer than 15 minutes.** The large model and everything around it are close to 9 GB. Jarvis works before all of it is there.
- **Programs that use Jarvis keep its files open,** for example the Claude app with `jarvis mcp serve`. The installer then cannot replace them, says so, and can try again.
- **An update that loses the internet in the middle** leaves the new source with the old packages. Jarvis may not start until the installer has run again.
- **Only tried on GitHub's Windows machines,** which have no microphone of their own, no graphics card, and a Windows made for servers.

### R112. Several things at once

- **Talking over Jarvis has never heard a real person.** What is known: on your laptop Windows says that it takes the speakers out of the microphone for speech. How well it does, with your speakers at your volume, only a try can show. After a report on 2027-01-02 of a voice that broke off in mid-sentence, Jarvis no longer stops before it knows that somebody means it (ADR-204). The log says each time when it heard something for nothing. If it becomes quieter by itself or does not notice you, `[voice] talk_over = false` turns it off.
- **It uses a part of Windows that few programs use.** A driver update can change it. Then talking over is off and everything else works.
- **Tasks across apps are as good as the small model that plans inside each app.** The values that are carried are checked; whether it found the right total is not. The plan is shown before your yes.
- **A background task and you share one screen.** When it needs the window in front, it takes it. Moving your mouse or typing stops it, as before.
- **An app that opened early stays open** when the rest of the sentence turned out to mean something else.
- **"Show me how" can point at the wrong thing.** It presses nothing, so the worst is a wrong hint.

### R123. The second ear

- **It takes about 1 GB of memory** for as long as Jarvis runs. With 16 GB, a browser, and the language model, that can be too much. "Go back to the old hearing" gives it back.
- **It was measured with recordings and computer voices,** on GitHub's machines ([benchmark](benchmarks/ears.md)). Your voice, your microphone, and your room were not part of it, and neither was a PC with a graphics card, where Whisper goes first.
- **Seven to twelve of 100 commands are still misheard,** and more than 20 with people talking. What is risky reads back what it understood and asks, as before.
- **A wrong text that is a command is believed.** When the first ear hears "close this" for "close Chris", a rule knows it, and the second is never asked. That happened in 2 of 100 commands, as often as with Whisper alone.
- **Not with Hindi.** While "understand Hindi" is on, this ear is left out.
- **Live words can differ from the final text** in dictation, because they come from two models.

### R111. The hello and the light

- **For five seconds the screen is dark.** When the program is killed in that time, Windows removes the window with it. When drawing fails, Jarvis takes it away. Neither was seen to go wrong; only the second is tested.
- **One screen only.** The hello and the light are on the main one.
- **The light is drawn by the graphics chip** and was measured on one laptop. On battery it costs something for as long as Jarvis listens; with hands-free on that is only while somebody talks.
- **A screen recording does not show it,** which also means that a demo video needs a camera or `jarvis notch demo`.

### R110. Hindi

- **About one command in five is not understood,** and of sentences it was never tuned to, more than one in four ([benchmark](benchmarks/hindi.md)). Those were computer voices. Nobody has said one of them to a real microphone yet.
- **It can do something else than you said.** In the benchmark that happened in 4 to 8 of 100 commands, mostly opening something whose name was heard wrong, which then is not found. What is risky asks first, as always, and says what it is about to do in English.
- **An English sentence can be taken for Hindi.** That was 1 to 7 of 100 pieces of real English speech. Then the local model gets a sentence that makes no sense.
- **Short commands are the hardest.** "Ruko" and "wapas jao" have too little sound in them. "Stop" works in every language setting, and so do the keys.
- **Words that mean two things:** "band karo" closes an app and switches off a sound, and "laptop band karo" shuts the laptop down after a question. "Kal" is yesterday and tomorrow; Jarvis always takes tomorrow.
- **Everything beyond the rules depends on the local model's Hindi,** which is fair and not good. Long sentences come out wrong more often than short ones.
- **Hindi letters on the notch are shown as they sound.** The font it draws with has none, and shaping them properly needs a library that is not there.
- **Telugu is not in it.** Nothing was found that is small, free, and hears it well.

### R109. Whose voice it is

- **It is a filter and not a lock.** A recording of you sounds like you, and so does a good imitation by a computer. It keeps out visitors and the television. What is risky asks as before, and Windows' own lock is the lock.
- **It makes mistakes in both directions.** Measured with Telugu speakers of the same sex: 1 to 5 of 100 commands of somebody else get through. In quiet, up to 3 of 100 of your own commands of one second are turned away and hardly any longer ones; with people talking in the background it is 11 to 30 of 100, and 1 to 8 for commands of two seconds ([benchmark](benchmarks/voice-check.md)).
- **Some people sound alike.** Brothers and sisters, or a parent and a grown child, can be too close. That was not measured.
- **Half a second says little.** A bare "yes" or "stop" is the hardest. Jarvis asks for a longer yes then.
- **You change too:** a cold, a whisper, another microphone, a headset, the far end of the room. The talk key always works. With a new microphone say "learn my voice" again.
- **When two people talk at once,** it is one mixed voice for Jarvis, and it can go either way.
- **Before the first time, anybody can be first.** Until a voice is known, whoever says "learn my voice" is the one Jarvis knows. After that, a change asks and has to be held.
- **Claude's microphone and Wispr Flow hear everybody.** Jarvis can only check what goes through its own microphone. When "type" uses Claude's, everything said in the room is written.
- **Voice recordings are personal data.** Five short ones are in `%LOCALAPPDATA%\Jarvis\voice`, not encrypted, like the rest of that folder. "Forget my voice" deletes them. They are never sent or logged; the log has only how alike a voice was.
- **The network was trained on celebrities' interviews,** mostly in English. It told Telugu speakers apart less well than English readers. The limits are set for them, and stricter than English readers would need.

### R108. Names

- **Two computer voices are not you.** The numbers in [benchmarks/names.md](benchmarks/names.md) come from Windows' two Indian English voices and made-up names, and the limits were set on the same clips. Your own voice decides.
- **A person who is not in the list can be taken for one who is.** In the test 2 of 80 such clips opened somebody else's chat, both times Praneeth for Pranathi, and in most others Jarvis asked about a wrong name. Opening the wrong chat shows it on your screen; sending always reads the name back first.
- **The list is only as complete as WhatsApp's.** Jarvis sees the chats that are on the screen, not all of them. "Learn my WhatsApp names" scrolls through the list once, and moves your mouse pointer for that. Archived chats and contacts you never wrote to are not in it; importing your phone's contacts adds these.
- **A name you delete comes back** when WhatsApp shows it again. `[contacts] learn_names = false` stops that.
- **Names in Hindi or Telugu letters are read letter by letter,** without the rules for vowels that are not spoken. "Did you mean" can say such a name a little oddly.
- **A second listen takes time:** about as long as the first, and only when a name is not known. On a PC without a graphics card that is more than a second.
- **A name of one syllable** ("Uma", "Raj") sounds like many words. Give such people a nickname with `jarvis contacts alias`.

### R107. The Claude app, from outside

- **The names of its buttons can change with any update.** Jarvis goes by "Claude", "Code", "Pinned", "Dictate", "Remote Control", and "More options for ...", in English. Claude puts news behind some names ("Code, awaiting your input"), so the first word counts there. When one is gone Jarvis says so and presses nothing else. Written for version 20.10192.
- **What the microphone button is called while it listens was not seen.** Jarvis takes every button beside the box with "dictation" in its name for "on", and never presses one that would throw your words away. Without a button it uses the shortcut Claude names, Shift+F10.
- **What you say into Claude's microphone goes to Anthropic.** Jarvis's own typing by voice does not. Choose with `[claude] microphone`.
- **Jarvis hears you at the same time,** to notice "stop typing". When Claude writes that down differently than Jarvis heard it, the words stay in the box. Look before you send.
- **The microphone goes off** when you switch to another window, after 20 seconds without a word, with the stop key, and when the PC locks. When Jarvis cannot turn it off, it says so aloud. If Jarvis itself is killed meanwhile, Claude's microphone stays on until you press its button.
- **The side menu can be changed.** Claude has "Edit sidebar", and an item that you hide there cannot be opened by voice either. Jarvis says that it does not see it.
- **Claude's pages open dialogs of their own.** Opening Projects showed "Finish GitHub setup" on the user's PC, and nothing behind it can be read. Jarvis names the dialog and waits for you.
- **Usage is as fresh as Claude's own window.** Jarvis reads the bars as they are and does not ask Anthropic. Claude comes to the front by itself for that moment, under a second, and then Jarvis brings back the window you were in.
- **Remote Control** lets every device with your Claude account go on with that session, on the files of this PC. Jarvis asks you, and then answers Claude's own question about it too. When Claude words that question without "remote control" one day, Jarvis leaves it to you.

### R106. Held buttons, Undo, and the orb out in an app

- **Which button is final is a guess in other apps.** Jarvis goes by English words in its name. "Remove" is not one of them, because it often only takes something off a list, and a button with only a picture has no name at all. Both still ask, as before, but a tap is enough.
- **Holding with a finger has not been tried.** Windows turns a long touch into a right click. The notch asks Windows not to, and no touch screen was there to test it.
- **A spoken yes is one word,** also for something final. Who has your microphone has your yes, until Jarvis knows your voice (R109).
- **Undo is as good as its parts.** A file that somebody moved in between stays where it is, and an app that is opened again does not come back with its old windows.
- **Not every app says where its text cursor is.** Then the orb stays in the notch while Jarvis types. In a page with zoom or two columns the orb can be a little off. What Jarvis types and clicks does not depend on it.
- **One screen.** The orb flies on the main screen's scale. A second screen with another scale has not been tried.

### R119. What was attacked, and what was not

- **A program that holds the database for good** keeps Jarvis from starting, after about 22 seconds, with a window that says so.
- **Who floods the Wi-Fi with connections before the encryption begins** still costs the PC memory for a minute each. The limits count only after that.

### R120. Old phones, new phones, and tablets

- **Everything was tried in emulators.** Makers such as Xiaomi, Oppo, Vivo, and Samsung change Android: they end apps to save the battery, and hide switches. None of that was seen. On such a phone, allow Jarvis to run in the background.
- **When Android ends Jarvis, only you can turn it on again,** in Accessibility. Its page says so. On Android 10 that now and then needed two tries in the emulator.
- **Android 8 has no screenshot and no lock for an app.** Jarvis says so.
- **"Wake me at 7 tomorrow"** before 7 in the morning: a clock app takes only the next 7:00, which is today. Jarvis opens the clock instead and says why.
- **A card covers the lowest part of the screen** while it is there. On a tablet it is as wide as the screen.
- **On a slow phone two commands within the same second** can arrive in the other order, such as "go back" and "show notifications".

### R121. Searches go through somebody else's free service

Since Phase 62 a search goes to Keenable first (ADR-199). It is free without an account, and that is the risk: it can end, change, or get slower, and nobody has promised anything. Then `ddgs` and Wikipedia answer, later and less well, and nothing else breaks.

What its terms said on 2 January 2027: free use is for yourself and must not be resold, and what is searched for may be used, without what identifies you, to make the service better. Who does not want that takes `keenable` out of `engines` in `config/local.toml`; then it is never asked. Who passes Jarvis on as a product of their own needs an agreement with the service, or does the same.

### R122. Apps change their keys and the names of their buttons

Since Phase 63 a file says what each app can do (ADR-202), and the app does not know about that file.

- **What was tried in the real app:** File Explorer, VS Code, Google Maps, and the names of YouTube's buttons, on GitHub at every change of the files. **What was not,** because it needs an account or a licence: Word, Excel, PowerPoint, Zoom, Teams, Spotify, Gmail, Google's documents, and Meet. Their keys are from the makers' own lists, read on 2 January 2027.
- **Not found in such a list,** but known from use: in Word the keys for the word count, a footnote, and reading aloud; in PowerPoint those for duplicating a slide; in Google Slides the show from the beginning; and the names of some buttons in Zoom, Teams, and Spotify.
- **The keys are those of an English keyboard and the names those of an English app.** With a German Word "bold" is another key. Then somebody has to write a file for it ([APPS.md](APPS.md)).
- **When nothing happens,** Jarvis looks at the window, says so, and does not say "Done". A key that now does something else is the worse case: Ctrl+Z takes back nearly all of them, and what deletes, records, or runs a program asks first.
- **A mute key that switches** ("mute" and "unmute" are the same key in Zoom and Teams) is pressed only when no button shows how it is now. Look at the meeting when it matters.

### R124. Parts that may not be sold

Jarvis's own code is MIT, and using it yourself is fine. Whoever sells something built on it has to replace or check these first (read on 2027-01-02, no legal advice; all parts are in [STACK.md](STACK.md)):

- **The wake word.** The ready-made "Hey Jarvis" model of [openWakeWord](https://github.com/dscripka/openWakeWord#license) is CC BY-NC-SA 4.0: not for commercial use. The code is Apache-2.0, so an own word can be trained.
- **The voice.** The default Piper voice [alan](https://huggingface.co/rhasspy/piper-voices/blob/main/en/en_GB/alan/medium/MODEL_CARD) says "Not licensed for commercial use". The voices `en_GB-cori-high` and `en_US-norman-medium` are public domain by their cards. Piper itself is GPL-3.0.
- **Market data.** yfinance reads Yahoo's pages, which are meant for personal use.
- **Web search.** The free service that is asked first is for personal use ([R121](#r121-searches-go-through-somebody-elses-free-service)).
- **Hermes 3** is built on Llama: a product has to show "Built with Llama" and pass the licence on.
- **The name.** Marvel has a trademark on "Jarvis" for software, and other companies gave the name up after a letter from its lawyers.
