# Privacy

Jarvis runs on your own PC and your own phone. There is no Jarvis server, no account, no usage statistics, and no crash reports: nobody, its author included, learns that you use it or what you say to it.

Your voice, your WhatsApp messages, notifications, email, calendar, files, clipboard, what is on your screen, your contacts, and what Jarvis remembers about you are never sent to a cloud model. The code labels them private and raises an error before such a request leaves ([ARCHITECTURE.md](ARCHITECTURE.md), section 6).

Some things you ask for need the internet. This is all of it.

## What goes out without being asked each time

| When | To whom | What they get |
|---|---|---|
| Once a day, only when Jarvis was installed with the installer | GitHub | the question "what is the newest release?". Nothing about you or the PC. Off with `[updates] check = false` in `local.toml` |
| At the first start, and when you turn on a feature that needs one, after your yes | Ollama, Hugging Face, and the Python package index | a download: the language model, speech recognition, the voice, Hindi, or the model that tells your voice from others |
| The phone's own model, after you press the button | Hugging Face | a download of 2.5 GB, only on Wi-Fi |

## What goes out because you asked

| You say | To whom | What they get |
|---|---|---|
| "what's the weather", "will it rain in Pune" | Open-Meteo | the place's name |
| "search the web for ...", "who won the match yesterday" | Keenable. Only when it does not answer: the search engines that the `ddgs` library asks (Brave, DuckDuckGo, Google, Mojeek, Startpage, Yahoo, and others), and then Wikipedia | the words to search for |
| "summarize https://...", "open ..." | that website | what any browser sends it |
| "price of Reliance shares" | Finnhub, Twelve Data, Alpha Vantage (only with your own keys), or Yahoo Finance | the company's symbol |
| "bitcoin in rupees", "convert 100 dollars" | CoinGecko, Frankfurter, open.er-api.com | the currencies |
| "brief me" | the news feeds in your settings | the request for the feed |
| "show the lyrics" | LRCLIB | the song's title and singer |
| a hard public question, or "think harder" | Groq or OpenRouter, only if you put your own free key in `.env` | the question and the public part of the conversation, never anything private |
| "remind me on my phone", a question from Claude Code while you are away | your phone directly (KDE Connect). Away from home, and only if you set one up: the ntfy server you chose, or Twilio for a call | the text of that alert or question |
| "open WhatsApp", "play ... on YouTube", your mail, your calendar | the site or app itself, in your own browser, with your own sign-in | what it gets when you do it yourself |
| something in the Claude app or Claude Code | Anthropic, through the app you already use | what you dictate into it |

Which search services are asked, and in which order, is up to you: `engines` under `[search]` in `config/local.toml`. Each of these services has its own privacy policy. When a request fails, Jarvis may ask Microsoft's connection check (`msftconnecttest.com`, which Windows uses too) whether the internet is there at all.

## The phone

The Android app talks to the PC you linked by scanning a code, straight over your Wi-Fi or your own Tailscale network, encrypted, with a key that only that PC and that phone know. If you saved the address of a model yourself, it talks to that one. It asks for the microphone (to hear you), the camera (to scan the code), contacts (to find whom you mean), and the accessibility service (to press and read the screen for a task you gave it). Banking and payment apps, password fields, and the lock screen are refused in code.

## Where your data is, and how to delete it

Everything Jarvis keeps is in `%LOCALAPPDATA%\Jarvis` on your PC: settings, memories, notes, the log of what it did, and the models. "Forget ..." deletes a memory, `jarvis audit` shows the log. Removing Jarvis in Windows Settings asks whether this folder should go too. On the phone, uninstalling the app deletes everything it kept.

Recordings: what you say is turned into text on your PC and the sound is thrown away, in meetings too. Two things are the exception, and both only when you ask for them: the sentences you read to teach Jarvis your voice, and the ones to teach it your "Hey Jarvis". They stay in that folder. "Forget my voice" deletes the first.

Commands and answers are deleted after 90 days, the log of what Jarvis did after a year, and the text of notifications after a week. The `keep_days` lines in the settings change that.

## Questions

Open an issue, or for anything that should not be public, use "Report a vulnerability" on the repository's Security tab ([SECURITY.md](../SECURITY.md)).
