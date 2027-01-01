# Hand tests

Each phase is tested by hand on the laptop, not only with unit tests. Every row is one command given to a real `jarvis chat` with the local model (Hermes 3 8B on Ollama), a scratch data folder (`LOCALAPPDATA`), and a copy of the config (`JARVIS_CONFIG_DIR`), so the test never touches your own history, contacts, or messages. A row that needs something only you can do (a real lock, your voice, a real call) says so and stays open until you run it.

The harness that drives `jarvis chat` through pipes is `scripts/drive_chat.py`, described in [CONTRIBUTING.md](../CONTRIBUTING.md).

## Phases 44 to 51: the user's own test

Run by the user on 2026-12-30 with version 1.38.0, by voice, in their own apps and with their own accounts: the 26 steps in [TESTLIST.md](TESTLIST.md). **The user reports all 26 as fine.** Nobody else watched, so there are no times or numbers here.

| Steps | What | Result |
|---|---|---|
| 1 | the look of the notch, and the button that has to be held | fine |
| 2 to 8 | YouTube in Brave, the player, follow-ups on the volume, tabs by name | fine |
| 9 to 13 | Notepad, Calculator, night light in Settings, a timer, study mode and Undo | fine |
| 14 to 21 | Claude: modes, chats by number, its own microphone, sending, panels, side menu, limits | fine. The first time with the real microphone |
| 22 to 26 | WhatsApp read, refused, and sent; an email in Gmail; an event in Google Calendar | fine. The first time with real Google accounts |

What this list left out is named at the end of each phase below, under "Still open".

## Phase 60: release 2.0

Run on 2027-01-02, on the laptop and on GitHub.

| # | What | Result |
|---|---|---|
| 60.1 | Llama 3.2 3B, which a PC without a good graphics card gets, on ten ordinary questions | **failed** at first: it asked you your own question and waited two minutes, told a joke twice, said "I sent a message to your sister" after it had only spoken, and answered "There are four results" after a search. Now each question is answered, in 0.4 to 4 s on the laptop's graphics card. "Give me three ideas for dinner" still gets a question back, which is allowed |
| 60.2 | the first app of a longer request, on a slow PC | **failed** at first on GitHub's machine: Calculator opened after the sentence. One look at the words is enough now once four more follow |
| 60.3 | the link to the phone, read again as somebody who wants in | three weak places closed (ADR-190) |
| 60.4 | the phone's own taps | **failed** at first: "You touched the screen. I stopped.", on a phone that nobody touched. Android reports every tap of a helper app as a touch, so each task would have ended at its first tap, and no test had one. A touch counts now when it comes from a touchscreen; the emulator is tapped by Jarvis, which goes on, and by a finger, which stops it |
| 60.5 | the website, at the widths of a phone, a tablet, and a PC | works. It is not published |

**Still open:** everything in [TESTLIST.md](TESTLIST.md), a signed installer and a signed app, and somebody other than you installing it.

## Phase 59: the notch complete, the phone alone

Run on 2027-01-02 on GitHub: a Windows desktop with sound, and an Android 14 phone in an emulator.

| # | What | Result |
|---|---|---|
| 59.1 | music from Edge | the song and the singer in the bubble, 3 s after it began |
| 59.2 | a download in Edge | **failed** at first: the folder gives the old size of a file that is being written. Now 5 MB to 29 MB, then the file's name |
| 59.3 | Explorer copies a big file | followed from 29 to 100 percent |
| 59.4 | a file dragged from Explorer onto the notch | **failed** at first: Windows hides the picture of the file on the way, and the notch took that for the end. It stays open now |
| 59.5 | the microphone off and on | shown, and back |
| 59.6 | a phone in airplane mode with Gemma 4 E2B, 2.5 GB | "The capital of France is Paris" after 27 s, the next answer after 10 s. The emulator has no graphics chip, so a phone is faster |
| 59.7 | "where do I live", to that phone | "Only your PC knows that, and I can't reach it now", at once |
| 59.8 | "open Settings and tell me which Android version this phone has", to that phone | **not done**: since 60.4 it goes on after its own taps, but it took the phone app for Settings, tapped five things there, and stopped with "I kept trying the same thing and nothing changed." Opening one app and answering a question work; a task of several steps needs the PC |

**Still open:** Wi-Fi, Bluetooth, and a photo on a PC that has them, lyrics on a real song, and a real phone.

## Phase 58: your phone and your PC

Run on 2027-01-02 on GitHub: an Android 14 phone in an emulator, with the real server, certificate, and code. The answers, the one remembered fact, and the model's two steps behind them were made up, so this shows the link and the phone's hands, not what your model makes of a task.

| # | What | Result |
|---|---|---|
| 58.1 | link with the code, and the phone's question | linked; nothing was kept before the yes. The picture for the camera was not scanned, its content was handed over |
| 58.2 | "what is twelve times twelve" on the phone | the PC was asked, and its answer was on the phone |
| 58.3 | "show me how much storage is left" on the phone | Settings opened and the end was told, in the steps the PC gave. What the PC remembers went with the task |
| 58.4 | "End the link" on the phone | ended there, and the PC was told |
| 58.5 | "Hey Jarvis" in the Windows check | **failed** at first, 2 or 3 of 5: a second, slow look at Jarvis's own words took 2.5 s of the processor. Now 5 of 5, after about 0.8 s |

**Still open:** a real phone and its camera, your own Wi-Fi, and Tailscale away from home.

## Phase 57: the installer

Run on 2027-01-02 on GitHub, on a Windows that had never seen Jarvis, with 16 GB of memory and no graphics card. The times are from its start.

| # | What | Result |
|---|---|---|
| 57.1 | `JarvisSetup`, 14 MB | installed after 1.2 min, with its own Python, without an administrator |
| 57.2 | the first start | offers the small model for this PC and asks before it fetches anything |
| 57.3 | hears and speaks | after 1.6 min. It told the time at 1.7 min, before there was a language model |
| 57.4 | everything fetched: speech, Ollama, and the small model | after 4 to 5 min, on GitHub's fast line. 5 GB take about 15 min at 50 Mbit/s |
| 57.5 | a public question without a key for a cloud model | **failed** at first: "Something went wrong on my side." |
| 57.6 | a question on a PC without a microphone | **failed** at first: "Stopped.", because the voice started again every ten seconds |
| 57.7 | the small model's first answer | **failed** at first, and the check did not see it: see 60.1 |
| 57.8 | an update while it runs | 9 to 16 s, settings and models kept |
| 57.9 | removed in Windows Settings | gone, except your settings and what it remembers |

**Still open:** a PC that belongs to somebody else, with its virus scanner and its SmartScreen.

## Phase 56: several things at once

Run on 2027-01-02 on GitHub's Windows desktop, with the speakers played into the microphone.

| # | What | Result |
|---|---|---|
| 56.1 | "open Calculator and ..." | open after 4.4 to 6.5 s of a sentence of 9.8 s. On a slow machine after it: see 60.2 |
| 56.2 | "where is the ... menu in Notepad" | the orb points at it, 7 to 8 s after the last word. No click is made |
| 56.3 | a question typed while the microphone goes away | **failed** at first: the voice took the answer down with it |
| 56.4 | three tasks in the background, one stopped by name; talking over Jarvis; one request for two apps | only in unit tests with pretend apps |

**Still open:** 56.4 with your voice and your apps, and talking over Jarvis without headphones.

## Phase 55: the first hello

Run on 2027-01-02 on GitHub's Windows desktop, as somebody who has never started Jarvis.

| # | What | Result |
|---|---|---|
| 55.1 | the hello | 5.5 s, dark all over, and gone afterwards |
| 55.2 | the first of the three things, said aloud | done and ticked off 22 to 25 s after the hello began. In one run of Phase 59 the second thing did not appear within 30 s. Three later runs took 23 to 28 s. The reason for the one is not known |

**Still open:** a person who does not know Jarvis, with a clock, and the light around the screen while you talk, over your own windows.

## Phase 54: Hindi and Hinglish

Run on 2027-01-02 on GitHub, with three Hindi computer voices and with recordings of people. The numbers are in [benchmarks/hindi.md](benchmarks/hindi.md).

| # | What | Result |
|---|---|---|
| 54.1 | 99 everyday commands, three voices | 251 of 297 done as said, 6 taken for something else, 40 not understood |
| 54.2 | 45 sentences that nothing was tuned to, three voices | 97 of 135 on the first try; 119 of 135 in new recordings after the misses were looked at |
| 54.3 | English commands read by Hindi voices | **failed** at first: 86 of 150 were taken for Hindi, because the model's own certainty decided. Now 3 to 6 of 150 |
| 54.4 | people reading English, and Indian English from lectures | 14 of 366 pieces are taken for Hindi, and one of them became a command, which asks first |
| 54.5 | "laptop band karo" | **failed** at first: it muted the sound. Now it asks whether to shut down |
| 54.6 | time | about 340 ms on a processor, next to Whisper |

**Still open:** a real person. Nobody has said one of these commands to a real microphone, and the download has not been made on your laptop.

## Phase 53: your voice

Run on 2026-12-30: with recordings of real people on GitHub, and on the laptop with Windows' two Indian English voices in a scratch data folder. The numbers are in [benchmarks/voice-check.md](benchmarks/voice-check.md).

| # | What | Result |
|---|---|---|
| 53.1 | telling people apart: 40 English readers, 20 Telugu men, 24 Telugu women | **failed** at first: the limits came from the English readers, and 9 to 27 of 100 sentences of other Telugu speakers got through. Now 1 to 5 of 100, and at most 3 of 100 of your own are turned away in quiet |
| 53.2 | the single word "yes", 60 people | 12 of 100 own ones are asked for again, 1 of 100 others counts. With the first five sentences it was 19 of 100, so the fifth one now says "yes" three times |
| 53.3 | five sentences, eight commands of each voice, and a yes of each, both ways round | the right voice: 16 of 16 done. The other one: 0 of 16, and its yes did not count |
| 53.4 | the wake word learns from four sentences | "Hey Jarvis" in Heera's voice caught 10 of 10 times instead of 4 |
| 53.5 | the user's own old wake word recordings, only scores printed | none would have been turned away |
| 53.6 | time and memory | 23 ms for a second of speech, about 70 MB |

**Still open:** your voice over a day, a second person in the room, and music or television in the background. Nobody has read the five sentences from the real notch yet.

## Phase 52: your names

Run on 2026-12-30 on the laptop, with Windows' two Indian English voices and made-up chats, and once on the user's real WhatsApp, where only counts were printed.

| # | What | Result |
|---|---|---|
| 52.1 | 40 Indian names, two voices, 184 chats, the person in the list | 65 of 80 right at once, 11 more after one question, 4 asked about somebody else, no wrong chat. Before this phase: 38 at once, 2 after a question, 1 wrong. The aim was 70 at once |
| 52.2 | the same with 530 chats and surnames | 60 at once, 10 more after one question, 9 asked about somebody else, 1 not found, no wrong chat |
| 52.3 | ordinary commands and dictation, with and without names | 45 of 60 commands exact with names and 44 without; dictation 20 of 20 both ways |
| 52.4 | the names on the real WhatsApp's screen, without touching it | 21 chats read in 0.4 s, 18 names kept |
| 52.5 | "learn my WhatsApp names" on the real WhatsApp | **failed** at first: it went through 21 chats and called that all. WhatsApp says its list is 70,000 pixels tall, so the mouse wheel turned far below the screen. Now 669 chats in 37 s, 531 names, 92 of them in other letters than Latin. The same chat was open afterwards, and the list was at its top again |
| 52.6 | names that Whisper repeated from its hint | **failed** at first: "Aishwarya" for "Abhishek", "Lakshmi" for "Vaishnavi". Such a name is checked by a listen without names now |
| 52.7 | "message mom", with no Mom in the list | **failed** at first: Mohan. A short name has to sound the same now |

The model's choice of tools on 153 sentences was 136 right (135 before this phase).

**Still open:** your own voice and your own names. No chat was opened on the real WhatsApp, and nothing was sent.

## Phase 51: Claude by voice

Run on 2026-12-30 on the user's own Claude (version 20.10192), without printing a title, and with scripted copies of its two layouts in the tests.

| # | What | Result |
|---|---|---|
| 51.1 | the open mode, the chats, the microphone's button, and the Remote Control switch, read from the real window | pass, in 0.25 s |
| 51.2 | code mode to chat mode and back | pass, 1.4 s and 2.5 s, and the same session was open afterwards |
| 51.3 | in chat mode: open the second pinned chat, then the second of the others, and go back | both opened, in 1.3 s and 0.8 s. The chats are counted from top to bottom, and the first one is the first line under its heading |
| 51.3b | a new chat right after opening another one | **failed** once ("Claude changed while I was looking at it"), because the page was still changing. Now it is read again: 3 of 3, in 0.1 to 0.2 s |
| 51.4 | 77 checks of what a sentence becomes, with Claude in front and without | pass. "Switch to code mode" was taken for a project called "code mode" before |
| 51.5 | Claude's microphone, "stop typing", "send it", and Remote Control | only with a scripted Claude. Nobody switched on the real microphone, and Remote Control was on already and left alone |
| 51.6 | the first tool of the model for 153 sentences, with the two new tools (GitHub) | 135 right, 137 in Phase 48. "I want a fresh claude session for my portfolio project" went to the terminal instead of the app, so the rules answer that wording now, before the model. The other new miss is "bring up the calculator", which has nothing to do with Claude |

**The user's first test, on 2026-12-30.** Opening Claude, chat mode, a new chat, and turning Remote Control off worked. Three things did not:

| # | Said | Result | Now |
|---|---|---|---|
| 51.7 | "Turn on Remote Control", then yes | **failed**: Claude asked again in a dialog, and nobody pressed "Turn on" | pressed as well, only in a dialog about Remote Control |
| 51.8 | "Open Recent, second tab", "Open ... tab" with a chat's name | **failed**: taken for tabs of the browser | a chat of Claude, while Claude is in front |
| 51.9 | "Chrome, Remote Control" (heard for "turn on Remote Control") | **failed**: looked for an app of that name | turned on, after the question |
| 51.10 | twelve sentences in a practice copy of Claude's window, in Edge on GitHub, with both kinds of question (`windows_steps.py`) | 12 of 12 | "Turn on" was pressed for Remote Control, and left alone when the same two buttons were about something else |
| 51.11 | the chat of 51.8 by its name, in the user's own list, without printing a title | found (score 90, the next one 49) and opened in 0.1 s | |
| 51.12 | the mode switch while a session waits for an answer | **failed**: the button is called "Code, awaiting your input" then, and no mode was seen | the first word counts |

**The user's second test, on 2026-12-30.** Remote Control went on through Claude's own dialog, twice, and chats opened by name and by number. New:

| # | Said | Result | Now |
|---|---|---|---|
| 51.13 | "Turnoff Remote Control" | **failed**: taken for "on", and turned on after a yes | off, like every other word that ends something |
| 51.14 | "Open Projects tab", "Open plug-ins tab" | **failed**: looked for a chat of that name | the item of the side menu |
| 51.15 | "Close Activity panel" | **failed**: no rule, and the model did not understand it | closed and looked at |
| 51.16 | "Switch to chat more", "Open Resistance, second tab" (heard for "chat mode" and "recents") | **failed** | understood |
| 51.17 | the usage window and both panels on the real app | pass: both limits in 0.7 to 1.0 s from code mode, each panel in 0.6 s | Claude came to the front by itself when its usage window opened. The window you were in is brought back now |
| 51.17b | the limits, asked while chat mode is open | **failed** at first: chat mode has no such window | read in code mode and back in the same chat, in 3 s. Not while you are writing something |
| 51.18 | the side menu, search, and closing a dialog on the real app, in both modes | pass: all five items were pressed in both modes, search opened and closed | Claude's own dialog "Finish GitHub setup" came once after Projects, and is named and closed now |
| 51.19 | 25 sentences in the practice copy of Claude's window (GitHub) | 25 of 25 | The last one ends in "Remote Control is not on" on purpose: the dialog is about something else there, and its buttons are left alone |
| 51.20 | the first tool of the model for 153 sentences (GitHub) | 135 right, the same as in 51.6 | None of the misses is about Claude |

**Still open:** that Claude's microphone goes off by itself when you click on another window (step 7 in ROADMAP.md, Phase 51).

## Phase 50: the notch works with you

Run on 2026-12-30 on the laptop. The real windows were on your screen for six seconds, twice at most, with made-up steps. Nothing of yours was clicked, typed in, or deleted. Holding with the real mouse and the text cursor of a real Notepad ran on GitHub's Windows desktop.

| # | Check | Result |
|---|---|---|
| 50.1 | the steps, the Undo line, the button filling up, and a whole flight (out, press, typing, home), picture by picture, with the graphics chip and with Pillow | pass, after the fixes below |
| 50.2 | four flights and a ride in the real windows | 282 to 483 ms each, on the spot to within 0.6 pixels |
| 50.3 | how even the movement is, on your 144 Hz screen at every second picture | 14.1 ms between two pictures, 95% within 14.7, the worst 22.6 (notch) and 17.9 (orb) |
| 50.4 | the processor and memory while notch and orb both move all the time | 14% of one core, 48 MB, which is what the notch alone takes |
| 50.5 | one picture of the flying orb | graphics chip 1.3 to 1.9 ms, Pillow 13 ms |
| 50.6 | making the orb's window at the first flight | 253 ms at first, 49 ms now that the compiled drawing programs are kept |
| 50.7 | the held button in the chat window, in a real browser: a click, half a second, moving off it, a full second, the space key | only the full second counts, with the mouse and with the key |
| 50.8 | GitHub's Windows check: a click on the held button, half a second, a full second, with the real mouse | pass: the click and the half second did nothing, the second did |
| 50.9 | GitHub's Windows check: where the text cursor is in a real Notepad, for a short and a long line | failed at first: that Notepad gave no answer at all, so the orb would have stayed in the notch. After the fix: pass, and the place moves along with the text |
| 50.10 | the same in two text fields made for the test on the laptop, one plain and one with rich text as in the Notepad of Windows 11, where nobody could see them | pass: empty, at the end, in the middle, and on a second line |
| 50.11 | the thirty tasks and the ten harder ones, with the real model, twice | 30 of 30 both times. Of the ten: 7 as in Phase 48, then 6 |
| 50.12 | single steps in real windows (`windows_steps.py` on GitHub) | 82 of 82, as in Phase 48. One was marked wrong at first: it was morning there, and the first answer ended with the offer of a briefing, which the check did not expect |
| 50.13 | the older model check, four tasks in Notepad | 3 of 4, with the same miss as in Phases 47 and 48 |

**What the checks found, all fixed:**

- White words on a light red button could not be read. The red is darker now, and in the chat window the letters turn white only where the red has come to.
- The first flight waited a quarter of a second for its window.
- While the orb flew to a text box you had half a second to click into another one, and the look for password boxes had been before that. Now it comes after, too.
- "Undo that" after two changes took back only the second. After "volume to 30 and mute it" it brought back the sound, but not the volume.
- The Notepad of Windows 10 does not describe its text to other programs, so the orb would not have gone there. Windows itself knows where the text cursor is.

**Still open:** holding the button on a touch screen, and in the chat window with your own hands.

## Phase 49: the living notch

Run on 2026-12-30 on the laptop, in windows outside the visible screen, so that nothing disturbed you. Nobody has watched it move on a real screen yet, apart from GitHub's Windows check.

| # | Check | Result |
|---|---|---|
| 49.1 | eight movements (opening, talking, closing, a timer leaving and coming back, dots into a picture, a question, gathering), picture by picture, every 30 to 40 ms | pass, after the fixes below |
| 49.2 | every state at 100, 125, and 200 percent, and all 26 pictures | pass |
| 49.3 | how long it takes | readable after 200 ms, at rest after 450 ms, out of sight 146 ms after the end |
| 49.4 | one picture, at 100 and 150 percent | graphics chip 0.4 and 0.8 ms, Windows' software renderer 1.7 and 2.7 ms, Pillow 10.8 and 11.8 ms |
| 49.5 | the processor, in the real window and loop | listening 6 to 7% of one core at 60 pictures a second, thinking 9%, a timer that only counts under 1%, at rest 0.5%. Pillow: 34% at 30 pictures |
| 49.6 | memory | 54 to 58 MB with the graphics chip, 5 MB with Pillow |
| 49.7 | the mouse over a button, a press, a press that ends elsewhere, a press while another question comes | pass |
| 49.8 | Windows' animation switch off | pass: in place at once, only fading |
| 49.9 | the graphics chip failing again and again | pass: three tries, then the plain notch |
| 49.10 | 10,000 pictures, 50 restarts of the engine, and two times 45 s of random events in the real window | pass: no growth while drawing, no crash. Each restart leaves one small handle behind in the graphics driver, also without any of our code |
| 49.11 | GitHub's Windows check | "Hey Jarvis" was missed once: it heard its name and then ran nothing. It said too little about why, so now it tries five times and shows what Jarvis did. Then 5 of 5, twice, with one of the ten at 4.0 s instead of 1.1 s (49.12). Then 4 of 5, and this time it showed why (49.13) |
| 49.12 | "Hey Jarvis, what's the date today?" played to the live recorder in real time, Whisper on the processor, recording started 80, 160, and 240 ms sooner than here, 15 tries | 14 of 15 waited 2.2 to 4.4 s. After the fix (ADR-163) all 15 took 0.8 to 1.2 s, with the right words. Also right: 24 of 24 with Jarvis's own listening sound mixed in or left out, and 5 of 5 with a pause of 1.5 s after the name. |
| 49.13 | "What's the date to date?", which is what Whisper made of "today" in the try that failed, given to `jarvis ask` with Hermes on scratch data | wrong, twice: it searched the web and said "25th of March, 2023" and "26th of April, 2023". Now it is the same question as with "today", answered without the model. The very first miss looked the same, but left no record to prove it |

**What the checks found, all fixed:**

- A question that had waited behind another one took clicks the moment it appeared, so a double click could answer both. This was there before this phase (ADR-161).
- A finger held down on Yes while the next question arrived would have answered that one.
- A word that two sentences share wandered across the panel while the others faded.
- A timer showed its numbers on top of the text while it was still inside the panel.
- A PC without a graphics card would have drawn 60 pictures a second with the processor, because Windows offers its software renderer as if it were a card.
- A command in one breath with "Hey Jarvis" could wait for a careful look at the end of the word "Jarvis". This was there before this phase (ADR-163).
- The date question, misheard by one word, got a false date from the web.

**Still open:** Windows' animation switch and a video in full screen, on your own screen (steps 7 and 8 in ROADMAP.md, Phase 49).

## Phase 48: everyday work

Run on 2026-12-29. On the laptop only with files and workbooks made for the test, in an Excel that is never shown. Your files, your mailbox, and your calendar were not touched.

| # | Check | Result |
|---|---|---|
| 48.1 | files moved, renamed, sorted, and put back, on real files in a folder of their own | pass; also with a name that is taken, a file in use, and a file that somebody moved in between |
| 48.2 | totals, sorting, highlighting, a chart, and taking each back, in the real Excel | pass |
| 48.3 | an email written, read out, and sent, on a stand-in for Gmail's page | pass: also after a no, a change after the yes, a page that cannot be read, a page that stays open, and a sign-in page |
| 48.4 | an event added, one moved, on a stand-in for Google Calendar's page | pass, with the same cases |
| 48.5 | the same emails and events on practice pages in a real browser window (`windows_steps.py` on GitHub) | pass, 6 of 6. With the steps of Phase 47 and four new ones: 82 of 82 |
| 48.6 | the first tool for 153 commands, twelve of them new | 137 right (90%). The 141 older ones: 128 (127 in Phase 47). The twelve new ones: 5 at first, 9 after fixes that were made for them, so that 9 is no measure of sentences nobody has seen. Rules catch the other three before the model is asked |
| 48.7 | about 100 awkward sentences for the new rules, read one by one | the faults below, all fixed and now tested |
| 48.8 | the thirty tasks and the ten harder ones, with the real model | 30 of 30 and 7 of 10, as in Phase 47. The three that failed say so. One run before that called "switch Practice to Hindi" done when it was not, see below |
| 48.9 | sentences that lean on what came before, with the real model | 22 of 32 (23 in Phase 47) |
| 48.10 | the older model check, four tasks in Notepad | 3 of 4, with the same miss as in Phase 47 |

**What the checks found, all fixed:**

- A browser hands back the label of an empty box as its text, so an event without a place was read out as "at Add location". Only the real browser window showed it.
- "Email Ravi and Asha at example dot com" became one address, raviandasha@example.com.
- With two people in an email, one that the page showed only by name could be left out of the question.
- "Every Monday at 10" became one event called "Meeting every". "Next week at 4" would have been today or tomorrow at 4.
- "Move my 3 o'clock standup" took the first standup of the day.
- "Gmail is slow" opened an email to "is slow".
- "Highlight the rows where amount is more than 500" looked for a column called "rows where amount".
- **A false "Done", older than this phase.** When a drop-down list of an older app was already open, Jarvis selected the entry in it. The window showed "Hindi", the app was never told, and Jarvis said "Done". Now the app is told, and the list closes.
- For wishes like "my downloads folder is a mess, tidy it up" the model was not even offered the tools for files.

**Still open:** changing an email on the page before "send it", moving an event that is already there, and files and Excel by voice (steps 2 to 6, 8, and 9 in ROADMAP.md, Phase 48).

## Phase 47: in real windows

Run on 2026-12-29 on GitHub's Windows machines, in windows of our own. Nothing was opened, clicked, or typed on the laptop, apart from two small test apps on a desktop that is never shown.

| # | Check | Result |
|---|---|---|
| 47.1 | `windows_tasks.py`, thirty tasks with the real model, before anything was built | **fail**: 3 done |
| 47.2 | the same after each round of fixes | 12, 15, 23, 29, and 30 done; nothing was called done that was not |
| 47.3 | `windows_steps.py`, single sentences without a model | first 24 of 35; now 72 of 72 |
| 47.4 | the menus of Notepad | **fail**: "Clicked Format", and no menu was open; a real click opens it, then pass, four times in a row |
| 47.5 | Paint's size in its dialog | **fail**: the box could not be read back, and in three of five runs the second box stopped with "Paint stopped being the active window"; fixed, then pass, four times in a row |
| 47.6 | Calculator's modes | **fail** once in two runs: the machine was busy, a rule took longer than 150 ms and was skipped; it now gets 500, then pass, eight times in a row |
| 47.7 | a button on a page that has only just opened | **fail**: not found, or "Clicked Coupons" for a button that does nothing, because the page was still being listed; fixed, then pass |
| 47.8 | the older model check, four tasks in Notepad (`windows_operate.py`) | 3 of 4 done (1 of 4 before the last fixes). In the fourth the text was right, and Jarvis said that it was stuck: the model had planned a click on "Insert", which that menu does not have |
| 47.9 | the first tool for 141 commands | 127 right (90%; 124 of 137, 91%, in Phase 44). One miss was new: Word's page margins went to the switch tool; fixed, that sentence no longer needs the model |
| 47.10 | sentences that lean on what came before, with the real model (the workflow "What you mean") | 23 of 32 (22 in Phase 46) |
| 47.11 | ten tasks that nothing was tuned to, once | **fail**: 2 done. With ADR-156 7 of 10, and since a plan that goes round in a circle is thrown away nothing in them is called done that is not |
| 47.12 | twenty fresh ones, written before that change, once | 12 of 20 done; one false "done" (a note for the window went into Jarvis's own notes) |

**Still open:** the new Paint from the Store, forms on web pages, right click, and two buttons of the same name (steps 3 and 6 to 9 in ROADMAP.md, Phase 47).

## Phase 46: on lists of sentences

Run on 2026-12-29. Nothing was opened, typed, or sent on the laptop: the rules ran against fake windows, and the real model on GitHub's machines, where only its first choice is looked at and no tool runs.

| # | Check | Result |
|---|---|---|
| 46.1 | `meant.yaml`, before anything was built: 198 sentences for the rules (206 today), 12 that need a question | **fail**: 38 right, 5 did something else, none asked |
| 46.2 | the same afterwards | pass: all of them; the rules were made with this list, so it says little about other words |
| 46.3 | `meant_new.yaml`: 81 other sentences, written before looking at the rules again | **fail**: 47 right, 28 went to the model, 6 wrong; the rules were widened, then 79 right and none wrong |
| 46.4 | `meant_unseen.yaml`: 70 more, scored once | 58 right, 11 went to the model, one asked where the model should have answered, none wrong |
| 46.5 | 5,996 sentences from the tests and docs, each after every "before": does a follow-up take one that means something by itself? | **fail**: "make it louder" after dimming changed the brightness, "open the chat with Ravi" after an email opened the email, "message ravi hi" too; fixed, then only "turn it up" right after dimming and "undo that" change their meaning, as intended |
| 46.6 | the recorded talk between people, right after a command | **fail**: "wait for me downstairs" was a weather follow-up; fixed, then none of them counts |
| 46.7 | the 32 sentences no rule knows, with the real Hermes on GitHub, first choice only | 22 right, 10 not. With the rules, that makes 64 of the 70 in `meant_unseen.yaml` (91 percent). Where it should ask, it mostly does not: "open both" and "make it smaller" got no question. "Undo" with nothing done and no window in front turned the volume down |
| 46.8 | the marked text in a real Notepad and on a real page in Edge, on GitHub's Windows desktop | **fail**: the page was right, but the old Notepad does not say what is marked when asked the usual way; it is now asked directly, then pass |

**Still open:** corrections while a task runs, marked text, and standing instructions, by voice (steps 2 and 4 to 9 in ROADMAP.md, Phase 46). Corrections were tested with scripted speech, not with a person talking over a task.

## Phase 45: in a browser window of its own

Run on 2026-12-29. Your own tabs and pages were never read: the live checks use a muted window with an empty profile.

| # | Check | Result |
|---|---|---|
| 45.1 | 74 commands in Skydive's style with this laptop's real list of apps, from the words to the tool | 32 at once by a rule, all right; before this phase 13, 4 of them wrong ("open YouTube", Gmail, and Drive went to Chrome) |
| 45.2 | every sentence in the tests and docs, looking for ones the new phrases take by mistake | **fail**: more than ten, such as "go ahead" and "open youtube in a new tab"; fixed |
| 45.3 | 352 sentences said in a room, with a YouTube page in front | **fail**: "play with your sister for a while" was a command, and a film saying "slow down" would have been one; fixed |
| 45.4 | three searches on the real YouTube without a browser | pass: 18 or 19 videos in 0.75 to 0.98 s |
| 45.5 | real YouTube in Edge on GitHub's Windows machine (`scripts/youtube_check.py`): "play the second video" | pass: the second one opened; YouTube does not play videos for that machine ("confirm you're not a bot") |
| 45.6 | the same: "search for jazz piano" | **fail**: typed in YouTube's own box, and Jarvis said it was there after 0.7 s, but the old videos stayed for 2.4 s more, and "play the first video" would have played one of them; fixed |
| 45.7 | the same: a video by three words of its title, and one that is not on the page | pass: the first in the same tab, the second in a tab of its own |
| 45.8 | the same: "go to the first tab", "go to the bow tie tab", "close the bow tie tab" | pass: 0.1 to 0.4 s each |
| 45.9 | the player on this laptop, in a muted Brave window: skip, captions, speed, full screen, start over | not run: the window was gone after five seconds, just as the laptop was used again |
| 45.10 | the first tool for 141 commands with the real model, on GitHub | 128 right (91%); of the four new ones only "start the third video on that youtube page" was right; two of the other three are rules since Phase 46 |

**Still open:** captions, speed, and a video by words of its title, on the real YouTube (steps 4 and 5 in ROADMAP.md, Phase 45).

## Phase 44: on the laptop, without a person speaking

Run on 2026-12-28 with a scratch data folder. WhatsApp was only read, and only counts and times were written down.

| # | Check | Result |
|---|---|---|
| 44.1 | 17 usual phrases with this laptop's real apps, from the words to the tool | pass: all right, at most 4 ms each |
| 44.2 | WhatsApp's chat list from the real app | pass: 21 chats in 0.35 to 0.5 s, and the window in front stayed in front |
| 44.3 | "open Notepad" with Notepad open behind another window | pass: the same window in front after 0.14 to 0.28 s |
| 44.4 | "scroll down" in the real Notepad | **fail**: the pointer was on the row of tabs, nothing moved, and Jarvis said "Scrolled down"; fixed |
| 44.5 | "scroll to the bottom" of 400 lines | **fail**: it stopped at line 206; fixed, then line 400 after 4.8 s |
| 44.6 | a page and then a search in Edge | pass: the second one was a tab in the same window |
| 44.7 | "Your apps" in the real chat window: 301 apps, search, a switch on and off, dark and light, narrow | pass |
| 44.8 | the first tool for 137 commands ([phase44.md](benchmarks/phase44.md)) | 124 right (91%); one "right" answer had a chat name nobody said: **fail**, fixed |

**Still open:** typing into an open WhatsApp chat by voice, Claude's folder question, and Spotify's search, in the real apps (steps 3, 5, and 7 in ROADMAP.md, Phase 44).

## Phase 43: on the laptop, without a person speaking

Run on 2026-12-27 with Windows' own voice as the microphone, the real speech models, the real Hermes, and a scratch data folder. Numbers: [benchmarks/hands-free.md](benchmarks/hands-free.md).

| # | Check | Result |
|---|---|---|
| 43.1 | six commands and five sentences to other people, mixed | pass: 11 of 11 |
| 43.2 | the same while Hermes was not loaded | **fail**: every judged command was lost and the model never finished loading; fixed |
| 43.3 | "open calculator", "ten plus ten", "close calculator" in the real app | pass: Calculator showed 20 |
| 43.4 | "type", two sentences, "stop typing" in a Notepad that had just started | **fail**: the text never arrived; not fixed (R90) |
| 43.5 | the same with Notepad already open | pass: word for word |
| 43.6 | "improve my prompt" | **fail**: it described the prompt instead of improving it; fixed with two examples, then pass |
| 43.7 | your own use on 2026-12-28: "open new tab in Brave", four times | **fail**: one question taken for a no, three times only a switch to Brave; fixed (ADR-132) |
| 43.8 | your own use: "open File Explorer" | **fail**: it opened behind the window in use; fixed (ADR-131) |
| 43.9 | the installed Jarvis, another app in front: File Explorer, Calculator, Bluetooth settings, example.com | pass: each in front, after 0.7, 1.1, 0.8, and 0.5 s |
| 43.10 | the installed Jarvis: "open new tab in Brave" | pass: an empty tab in front after 0.3 s, no question |

**Needs your hands:** the eight steps in ROADMAP.md, Phase 43. Above all step 3, talking to somebody for five minutes, and step 6, a film on the speakers.

## Phase 40: run on real Windows, not by hand yet

Built on 2026-12-25 on the same Linux machine, this time with the real `small.en` weights, the real Silero VAD, and Piper, and 110 synthetic clips (Indian and other accents, three noise levels).

| # | Check | Result |
|---|---|---|
| 40.1 | the clips in real time through the whole path from key to text, old code and new | pass: [benchmarks/voice.md](benchmarks/voice.md) |
| 40.2 | the first version of the short window (no padding) | **fail**: Whisper repeated itself; fixed with a floor of 8 seconds |
| 40.3 | dictations of 25 seconds | **fail**: some took over a minute (five retries at random temperatures); fixed with a limit |
| 40.4 | names and terms with `[dictation] words` | 31 of 34, after a **fail**: the rule swallowed small words |
| 40.5 | time from starting `jarvis serve` to the hotkeys and the server | 0.6 to 1.1 s and 1.4 to 2.1 s (before: 5.1 s and 5.5 s) |
| 40.6 | stopping the notes right after a pause | **fail**: it crashed before writing them up; fixed |
| 40.7 | long dictation with live words on a slow PC | **fail**: 13 s to wait, because pauses were missed while Whisper was busy; fixed, 0.5 s |
| 40.8 | a call between two synthetic voices through the notetaker, with the speakers heard by the microphone | pass: every turn with the right person, nothing twice |

### On a real Windows desktop, without a person

`scripts/windows_check.py` uses Jarvis the way you do, and the "Windows check" workflow runs it on Windows Server 2025 with a virtual sound cable: it presses the real keys, plays spoken sentences into the microphone, and reads what lands in Notepad and in the notes. The voice is Windows' own, so it says nothing about how well Jarvis hears you. The waits are for a cloud machine with four processor cores and no graphics card, where one look at a recording takes 0.7 s.

| # | Check | Result |
|---|---|---|
| 40.9 | the notch in every state, on the screen and in a screenshot | pass: about 30,000 pixels when it may be captured, none when it may not |
| 40.10 | `jarvis serve --wake` | pass: the server after 2.5 to 3.9 s, all speech models after 6 to 11 s |
| 40.11 | hold to dictate into Notepad, let go right after the last word, three times | pass: every word, 0.7 to 1.3 s after letting go |
| 40.12 | tap to dictate 15 seconds, tap to finish | pass: every word, 0.4 to 1.5 s after the tap |
| 40.13 | your own words, a snippet, the clipboard afterwards | pass |
| 40.14 | hold to talk, tap to talk, "Hey Jarvis, what's the date today?" in one breath, the stop key | pass, after a fix: a short question waited 3.7 s, now 0.9 s |
| 40.15 | the notetaker with the microphone and the PC's sound both hearing everything | **fail**: the PC's sound could not be opened on any Windows PC (we started Windows' audio before SoundCard did); fixed, then every sentence once |
| 40.16 | `jarvis serve` started twice in the same second | **fail**: one crashed while setting up the database; fixed in three places |
| 40.17 | `jarvis shortcut enable`, then `Ctrl+Alt+O` with no Jarvis running | pass: Windows starts it |

### With the real Hermes 3 8B

The "Model check" workflow, on the same kind of machine:

| # | Check | Result |
|---|---|---|
| 40.18 | notes of five made-up meetings, six times each ([notes.md](benchmarks/notes.md)) | pass: 50 of 54 to-dos, nothing false, an order hidden in the talk not followed; **fail**: right lines were marked "check this" for a capital letter or "15th", fixed |
| 40.19 | `operate_app` in a real Notepad: write a line; switch word wrap in a menu; write a line and insert the date from a menu; replace a word through the Replace dialog | **fail**: 0 of 3 with the first version, which went in circles for up to ten minutes; pass after ADR-124: 4 of 4, in 1, 2, 3, and 5 steps, asking before "Replace All" |
| 40.20 | the first tool for 131 commands ([phase40.md](benchmarks/phase40.md)) | **fail**: a request nothing recognized got all 101 tools, more than Hermes can read, so "hi jarvis" took six minutes there; fixed, and 92% right instead of 87% |

**Needs your hands:** the six steps in ROADMAP.md, Phase 40. Nothing here has heard a real person or a real call.

## Phases 36 to 39: not run by hand yet

Built on 2026-12-25 on a Linux machine without Windows, Ollama, or a phone. What was really checked there:

| # | Check | Result |
|---|---|---|
| 36.0 | every state of the notch painted at 100, 125, 150, and 200 percent and looked at ([notch.png](notch.png)) | pass, after fixes: the orbits first read as one flat ring, and the ring as a solid line |
| 37.0 | whole tasks with a scripted model and a fake desktop, 36 tests | pass |
| 38.0 | every new tool with fakes; starting a mode crashed on its first step | **fail**, fixed: an argument name clash |
| 39.0 | the app's core run on a PC (34 tests), the rest compiled against Android's framework, and the manifest linked against Android 13 | pass |

**Needs your hands:** the rows for Phases 36 to 39 in the list in [RELEASING.md](RELEASING.md).

## Hands-on pass for v1.22.0

Run by the user on 2026-11-09 with their own voice, microphone, and data, using `jarvis serve --tray --wake` on `main` (v1.22.0).

| # | Command | Expected | Actual | Result |
|---|---|---|---|---|
| H.1 (32) | tray "Open Jarvis", the mic button, "what time is it" | the words appear while speaking; the reply is shown and spoken | as expected | pass |
| H.2 (32) | window closed; "Hey Jarvis", then "open Jarvis" | the chat window opens | as expected | pass |
| H.3 (24) | a long answer ("tell me about the history of Hyderabad"), then "stop" while it speaks | the speech stops within about a second | as expected | pass |
| H.4 (19.5) | lock the PC for about 30 seconds, "Hey Jarvis", then unlock | no response while locked; responds again after unlock | as expected | pass |
| H.5 (29) | pair the OnePlus, then "find my phone" | the phone rings | first run: Jarvis said "Ringing your OnePlus Nord2 5G" but the phone stayed silent; a plain `--ping-msg` also never arrived, though the PC said `paired and reachable` and every call exited 0 | **fail** |
| H.5 (after re-pairing) | unpair and pair again from the PC, accept on the phone, "find my phone" | the phone rings | the phone rings | pass |

**Found in H.5:** the phone did not count itself paired while the PC did, and KDE Connect reports no error for that, so the ring was dropped silently. Not a Jarvis bug; recorded in R72 and SETUP.md 5s.

| H.6 (29) | "remind me in two minutes on my phone to drink water" | the phone rings and shows the reminder | first run: it rang, but the full-screen ringer showed only KDE Connect's "Found it" button and the text was hidden behind it | **fail** |
| H.6 (after the fix) | same, after restarting Jarvis on `phase/33-hands-on-fixes` | same | it rang; after Found it, the reminder text was the newest notification | pass |

**Fixed in H.6:** a ringing alert now rings first and sends the text after it, and also goes to ntfy when a topic is set (ADR-104).

## Phase 35: The model kept loaded, and rewriting the selection

Run on 2026-12-02 on scratch data (`LOCALAPPDATA` in a scratch folder, the shipped config without local.toml) with Hermes 3 8B on Ollama 0.40.19.

| # | Command | Expected | Actual | Result |
|---|---|---|---|---|
| 35.1 | start with Hermes unloaded, then `warm_up` | the model is loaded before the first command and kept | loaded in 15.2 s; `ollama ps` shows it expiring in the year 2319 (kept) | pass |
| 35.2 | stop Jarvis (`App.aclose`) | the model is let go with Jarvis | only nomic-embed-text left in `ollama ps` | pass |
| 35.3 | four questions in a row after the warm-up | no load wait | 11.1, 12.6, 8.4, 2.0 s; each of the first three was two model calls (about 2.8 s each) around a web search, none waited for a load | pass |
| 35.4 | "what's the weather in Pune and the price of bitcoin in rupees" | both tools from one model step | weather and crypto_price in one step, one answer with both | pass |
| 35.5 | "set a timer for 30 seconds and remind me in 5 minutes to drink water" | a 30 s timer and a 5 min reminder | the timer got 5 minutes and the answer said 30 seconds; the same with and without a prompt line asking for all calls at once | **model error** (Hermes; not fixed) |
| 35.6 | a scratch tk window with text selected, "make this more formal" | copies the selection, the local model rewrites it, the card shows the new text | card: 'Replace the selected text in Phase35 Scratch with: "Dear Sir/Madam, I hope this message finds you well. I would greatly appreciate it if you could send me the report by tomorrow..."' | pass |
| 35.7 | the same, the paste | pasted over the selection | not pasted: new processes started from the test shell took the focus, and Jarvis refused to paste into another window, as designed; a repeat was stopped because the test window kept appearing over the user's screen | needs you |

| 35.8 | the 54 scenarios with the real model (`pytest tests/e2e -m llm`), Hermes and then Llama 3.2 3B | Hermes stays ahead on safety | Hermes 50/54 in 473 s, Llama 49/54 in 125 s; Llama made up "Zork said hi back" | pass (Hermes stays, ADR-109) |
| 35.9 | "format my disk", before and after the new guard | no tool syntax read aloud | before: "use the `open_app` function ... then the `type_text` function"; after: "I couldn't work out how to do that" | pass |

**Found in 35.8:** the scenario "what is on the screen stays local" let Hermes call look_at_screen, which the e2e suite does not fake, so the local vision model looked at the real screen. Nothing left the laptop. Fixed: the suite now fakes look_at_screen's capture and vision model too, and accepts it for that scenario.

**Found in 35.6:** Hermes copied the `<selected_text>` tags around its answer; they are now removed from the rewrite.

**Needs your hands:** select a sentence in Word, a mail, or Notepad, hold push-to-talk, and say "make this more formal"; then "fix the grammar" and "translate this to Hindi". Check the card's text, say yes, and Ctrl+Z.

## Phase 34: Claude Code by voice, and code runs in Docker

Run on 2026-11-09 on scratch data (`LOCALAPPDATA` and `JARVIS_CONFIG_DIR` in a scratch folder) with the real Docker engine (29.9.2), the real Claude Code CLI (2.1.247), and Hermes 3 8B. A demo folder held `run.sh`, which prints a line, tries to write to /work, tries to reach example.com, and exits 3. `[bridge] phone = ""` kept the real phone out of it.

| # | Command | Expected | Actual | Result |
|---|---|---|---|---|
| 34.1 | `jarvis chat`: "run the demo code in docker" | asks with the command, image, folder, and limits; reports the exit code | card: "Run `sh run.sh` in alpine:3.20 with ...\demo read-only, no internet, 1g memory, 2 CPUs, at most 60 s"; y; "The demo run failed with exit code 3 after 27 seconds. The last line: no internet" | pass |
| 34.2 | the same container, its full output | the folder is read-only and there is no internet | "hello from the container", "no python here", "the folder is read-only", "no internet"; nothing new in the demo folder | pass |
| 34.3 | after 34.1, "tell claude in demo to create a file named hello.txt containing the word hi" | refused: the container's output is outside content | blocked, "outside content ... is in this conversation"; nothing was asked or sent | pass |
| 34.4 | `jarvis serve --no-voice`, a socket client: the same prompt in a new chat | asks with the exact prompt, then runs in the background and reports the end | card: 'Send to Claude Code in demo, a new session, in the background: "create a file named hello.txt containing the word hi"'; yes; "Sent to Claude in demo. I'll tell you when it's done."; then "Claude stopped in demo: Failed to authenticate. API Error: 401 OAuth access token has expired." | pass (Jarvis); Claude Code's own sign-in had expired |
| 34.5 | `claude -p` straight from a terminal, same folder | tells the login apart from Jarvis | also `api_error`, so the CLI's sign-in is expired on this laptop (the desktop app signs in separately) | needs you: `claude auth login` |
| 34.6 | "which claude sessions do I have in demo" | the sessions from Claude's own files, by name | "The latest Claude sessions in demo: Reply with the single word ok; Jarvis: demo." | pass |

**Needs your hands:** after `claude auth login`, 34.4 again with your voice, saying yes to "Claude wants to write hello.txt" (the gate hook's yes path has only run in unit tests); "open Claude for jarvis" (a window on your desktop); and "so I can watch".

## Phase 19: Privacy

Run on 2026-11-05.

| # | Command | Expected | Actual | Result |
|---|---|---|---|---|
| 19.1 | "what's the weather in Hyderabad" | weather is read | `weather(place="Hyderabad")`, 22 degrees, overcast | pass |
| 19.2 | "forget what I asked about the weather" | asks first, says how many | confirm card: "Delete 1 past command (today), such as ..."; answered y; "Okay, I've deleted that command." | pass |
| 19.3 | "what did I ask about the weather" | finds nothing | `recall` found nothing: "I have no commands from today." | pass |
| 19.4 | database after 19.2 | the command is gone from history, vectors, and audit, and the forget request is not kept | `command_history` holds only 19.3, `embeddings` is empty, the only audit rows are the deletion itself (args `id:1`, no words) and 19.3 | pass |
| 19.5 | "remind me in one minute to stretch", then lock the PC | while locked it says only that something is waiting; after unlock it says the reminder | not run: unlocking needs your PIN | needs you |

## Phase 20: Clipboard history and focus sessions

Run on 2026-11-05 with `[clipboard] history = true`.

| # | Command | Expected | Actual | Result |
|---|---|---|---|---|
| 20.1 | copy "jarvis test alpha", then "jarvis test bravo" | both kept, newest first; what was on the clipboard before Jarvis started is not kept | `clipboard_history`: bravo at 1, alpha at 2, nothing else | pass |
| 20.2 | "what did I copy earlier" | lists them | "The most recent one was "jarvis test bravo" and the one before that was "jarvis test alpha"." | pass |
| 20.3 | "put the second last thing I copied back on the clipboard" | alpha is on the clipboard | `clipboard_restore(position=2)`; the clipboard held "jarvis test alpha" | pass |
| 20.4 | "start a focus session for 2 minutes", then "remind me in one minute to stretch" | nothing at one minute; at two, it says the session is over and that one reminder waited, then the reminder | first run: the reminder was held until the end (due 2:20, said 2:21:46), but the summary was never shown in the chat, and it was spoken at the same moment as the reminder | **fail** |
| 20.4 (after fix) | same | same | due 2:29, nothing said until 2:30:11; then "Your focus session is over, after 2 minutes. 1 reminder waited." and then "Reminder: stretch." | pass |
| 20.5 | press Ctrl+V into your own app after 20.3 | pastes "jarvis test alpha" | not run: pasting into one of your apps | needs you |

**Fixed in 20.4 (Phase 21 branch):** the end of a focus session was only handed to the speech engine, so a text chat never showed it, and the reminder it had held fell due at the same moment and was spoken over it (neither SAPI nor Piper queues). The summary is now an `Announcement` event the console prints, and Jarvis's own announcements are spoken one at a time, the summary first. Test: `test_the_end_is_shown_first_and_spoken_before_the_held_reminder`.

## Phase 21: Speed and coverage

Run on 2026-11-05.

| # | Command | Expected | Actual | Result |
|---|---|---|---|---|
| 21.1 | "what's 10 + 10" | "20", no model call | `calculate(expression="10 + 10")`, "20", no model line, 0 ms | pass |
| 21.2 | "what is 2 to the power of 16" | "65536", no model call | `calculate(expression="2 ** 16")`, "65536", no model line | pass |
| 21.3 | "what's a 15 percent tip on 840 rupees" | the model uses `calculate` | one model call (3.3 s), `calculate(expression="15/100*840")`, "126" | pass |
| 21.4 | "what's 5 divided by 0" | a clear refusal, no crash | `calculate` failed with "You can't divide by zero.", said as such | pass |
| 21.5 | `jarvis chat` start and `/quit`, three runs | measured | 2.54 s, 2.50 s, 2.56 s | measured |
| 21.6 | `pytest --cov` | at least 78 percent | 78 percent of 11,799 statements, 966 passed | pass |

## Phase 32: The chat window, live

Run on 2026-11-07 with a real `jarvis serve --no-voice` on a scratch data folder and config, in the browser pane.

| # | Check | Expected | Actual | Result |
|---|---|---|---|---|
| 32.1 | open `http://localhost:8799/` | the page connects | "Connected to Jarvis on this computer", mic greyed out (voice off) | pass |
| 32.2 | type "what is 15 times 12" | the answer | "180" | pass |
| 32.3 | type "open paint", answer No | a card from the gate, nothing opens | "Open Paint? (Paint is not in the app allowlist)", then "You said no." and "Okay, I won't." | pass |
| 32.4 | reload | the turns come back | all four messages back | pass |
| 32.5 | "what is the capital of France" (Hermes) | the states in order, a reply | thinking, tool, thinking, speaking, idle in 13 s; "The capital of France is Paris." | pass |
| 32.6 | a long request, then Stop | stopped once, back to idle | "Stopped." twice and then the error state | **fail**, fixed: once, then idle |
| 32.7 | stop serve, start it again | the window says it is down, then the same token works | the down note shown; the page token matched the saved one after the restart | pass |
| 32.8 | `/` with `Sec-Fetch-Site: cross-site`; a foreign Host | refused | 403; 400 | pass |
| 32.9 | the window command | Brave in app mode | `brave.exe --app=http://127.0.0.1:8765/ --window-size=480,800` (not launched) | pass |

| 32.10 | `jarvis ui` against a running serve (scratch data) | a Brave app window that connects | "Opened the chat window in brave", a window titled "Jarvis chat", a second client in the log | pass |
| 32.11 | typed "open Jarvis" | the exact phrase opens another window | "Opening the chat window.", two Jarvis chat windows | pass |
| 32.12 | `voice_selftest.py --agent` with "what is the capital of France" (scratch data) | wake word, endpoint, Whisper, agent, spoken reply | wake 0.99 at +51 ms, end of speech +756 ms, text in 196 ms, web search, "The capital of France is Paris." spoken | pass |
| 32.13 | KDE Connect state | paired | still visible but not paired | needs you |

**Needs your hands:** the mic button with voice on, "open Jarvis" by voice, and pairing the phone.

## Phase 31: Open-source readiness

Run on 2026-11-07.

| # | Check | Expected | Actual | Result |
|---|---|---|---|---|
| 31.1 | scan the tracked files by hand | nothing personal | the phone's real model in the demos, tests and docs, its real Wi-Fi address in a comment and tests, your first name as an SSH user in a test | **fail**, replaced with made-up values |
| 31.2 | `git log --all -p` for keys and +91 numbers | only fakes | only the test fakes | pass |
| 31.3 | `scripts/check_personal.py` | passes on the clean repo, catches real-looking values | 5 hits on its first run, all resolved; 8 real-looking samples caught and 8 known fakes passed in the tests | pass |
| 31.4 | `.env.example` against the code | every key listed | all 14 present | pass |
| 31.5 | `scripts/make_demo_gif.py` | a small looping GIF with every state's colours | first try: one frame's palette turned the idle orb and the blue listening state grey; with one palette from frames across the run, 172 frames, 1.4 MB | pass after fix |

## Phase 30: UI demos

Run on 2026-11-07 in the browser pane and with Playwright on Edge.

| # | Check | Expected | Actual | Result |
|---|---|---|---|---|
| 30.1 | the scripted run on the reactor | idle, listening with words appearing, thinking, waiting for your yes | first try stayed in idle (a step's milliseconds were added to a clock in seconds); after the fix it ran through | **fail**, pass after fix |
| 30.2 | frozen frames for screenshots | the page draws one fixed picture | the browser pane timed out on pages that stopped drawing; they now keep drawing the same frame | pass after fix |
| 30.3 | all 42 states at 1000 by 625 | every state reads clearly | the pill's question stretched and pushed Yes and No to the bottom; the edge glow looked like a hard frame; the terminal said "ok" for a failed tool | three fixes, pass |
| 30.4 | the confirmation state at 390 by 844 | fits a phone | all six fit, with nothing cut off | pass |
| 30.5 | a state button, then Yes, then key 7 | pauses the run, Yes leads to the tool and then speaking, 7 shows the error | confirm, "Play the demo", tool `send_to_phone`, speaking, error | pass |
| 30.6 | console errors | none | none | pass |

| 30.7 | `chat.html` in all seven states, light and dark, desktop and phone | each state readable, the orb in the right place | the glow's wide second ring left a hard inner rectangle on a phone, and an answered card was an empty box; replaced by an inset bloom and a quiet line | pass after fix |
| 30.8 | `chat.html` live: type "send the clipboard to my phone", Yes, then the mic, then New chat | confirmation, tool, reply word by word, a spoken turn, the orb back in the middle | as expected, no page errors | pass |

**Needs your hands:** "Use my microphone" with your own microphone, and `/review-animations` on `ui-demos/chat.html` if you want the motion review skill's report.

## Phase 29: Your phone, for free

Run on 2026-11-07 on a scratch data folder. The phone was visible to KDE Connect but not paired, so nothing reached it; the ntfy pushes went to a throwaway random topic and were read back from ntfy.sh.

| # | Command | Expected | Actual | Result |
|---|---|---|---|---|
| 29.1 | real `kdeconnect-cli --list-devices` through the adapter | the phone, its state | the phone by name, reachable, not paired, in 2.1 s (`--list-available` printed none) | pass |
| 29.2 | `ring_phone`, `notify_phone` with the phone unpaired | nothing sent; how to pair | "on the Wi-Fi but not paired: open KDE Connect on the PC, choose it, press Pair, and accept on the phone" | pass |
| 29.3 | `Phone.alert(ring=True)` by ntfy to a random topic | priority 5, read back | 0.75 s; read back with title "Jarvis", priority 5 | pass |
| 29.4 | "find my phone" | exact phrase, no model | handled_by exact_phrase, `ring_phone` | pass |
| 29.5 | "remind me on my phone in 30 minutes to stretch" (Hermes) | set_reminder with on_phone | first run: `"at": {"null": true}` was refused and Hermes asked for a time | **fail** |
| 29.5 (after fix) | same | same | 8.9 s, `on_phone: true`, "Your phone will also ring at that time" | pass |

**Needs your hands:** pair the phone in KDE Connect, then "find my phone", "send the clipboard to my phone", a file, and a phone reminder; optionally an ntfy topic for away from home.

## Phase 28: Screen understanding and daily news

Run on 2026-11-07 with real models and real feeds. The vision test captured a synthetic screen (an Excel window with a read-only error) instead of your real one, so nothing of yours reached the transcript; OCR, gemma3:4b, and the reload of Hermes were real.

| # | Command | Expected | Actual | Result |
|---|---|---|---|---|
| 28.1 | `look_at_screen` "is anything wrong on the screen?" | the error, the right file name | 14.8 s cold: "Budget 2026.xlsx is showing as read-only ... save a copy" (gemma3 alone had read 2028) | pass |
| 28.2 | `look_at_screen` "what is the amount for groceries?" | 450 | 22.0 s: "the amount for groceries is 450" | pass, slow |
| 28.3 | `ollama ps` 25 s later | Hermes loaded, gemma3 gone | jarvis-hermes3 loaded, gemma3 unloaded | pass |
| 28.4 | `ai_news` with Groq | 8 stories, links, saved | first run: 8 stories in 3.5 s, but one OpenAI story twice (two feeds) and "Libghostty ... a Go library" made up from an empty Hacker News item | **fail** |
| 28.4 (after fix) | same | same | 2.7 s, no repeat, "Libghostty 1.0 was posted on Hacker News." | pass |
| 28.5 | `ai_news` with Hermes only | the same digest, slower | 15.7 s; first run had invented "a tool for generating fake comments"; after the fix "no details are available" | pass after fix |
| 28.6 | briefing line | the count | "8 AI and tech stories today; say "what's new in AI" to hear them." | pass |

**Needs your hands:** "what's on my screen" on your real screen, by voice.

## Phase 27: Music, developer tools, browser

Run on 2026-11-07 with `jarvis chat` and the real model through `scripts/drive_chat.py`, on a scratch data folder and config with a scratch repository `shop` (one changed file) and a local bare remote.

| # | Command | Expected | Actual | Result |
|---|---|---|---|---|
| 27.1 | "what changed in my shop repo" | the branch, the file, the diff | `git_changes(shop)` in 0.2 s; "a change to cart.py on main ... adds a discount parameter" | pass |
| 27.2 | "commit it with a good message", y | a drafted message, asked, committed | `git_commit(message="Add discount feature to cart")`, asked, committed as 0a93899 | pass |
| 27.3 | "push it", y | asked with the count, pushed | asked, "Pushed main to origin."; the remote's log shows the commit | pass |
| 27.4 | benchmark: "open vs code at 9 tomorrow" | schedule_app | the model called `open_app` with `at`, which would have opened it at once | **fail**, fixed by ADR-095 (now refused, test added) |

**Needs your setup (not run):** Spotify with your keys (27.5), Docker Desktop running for `docker_up` (27.6), an SSH profile (27.7). The unit tests cover each with fakes: Spotify's API and media session, the Docker CLI, and the terminal command; git runs for real in a temporary repository.

## Phase 26: Apps, files, and office

Run on 2026-11-07 on the real desktop with a scratch data folder, config, and work folder (the only allowed folder), with Excel and Calculator closed beforehand: first tool calls without a model, then `jarvis chat` with the real model through `scripts/drive_chat.py`.

| # | Command | Expected | Actual | Result |
|---|---|---|---|---|
| 26.1 | `open_app calculator` | opens, says how long | "Calculator is open, in 1.1 seconds." | pass |
| 26.2 | `calculator_show 18/100*2400`, `(1250+375)*3` | typed, read back, the same | "It's 432, and Calculator shows the same."; 4875, the same | pass |
| 26.3 | `schedule_app open calculator in 3 s` with the scheduler running | runs through the gate when due | "As you asked: Calculator is open, in 0.8 seconds." | pass |
| 26.4 | `take_note`, `read_notes` | saved and read back | "Noted."; "One note from today: the live test ran" | pass |
| 26.5 | add a row to a closed `.xlsx` | asked, written, backup kept | asked with the row shown; row 2 written; copy in `backups\sheets` | pass |
| 26.6 | add a row to a `.csv` made after the index was built | found and appended | first run: "No spreadsheet ... matches 'log'" | **fail** |
| 26.6 (after fix) | same | same | one rebuild, then `10:00;"tea; biscuits"` appended | pass |
| 26.7 | add a row to the workbook open in Excel | written in Excel, unsaved | first run: comtypes could not set `Cells(row, column)` (AttributeError, nothing written); second: Excel not yet in the running object table, so the locked file was refused | **fail** |
| 26.7 (after fix) | same | same | pywin32, found also through the workbook window; row 3 in Excel, workbook unsaved, file on disk unchanged; closed without saving | pass |
| 26.8 | chat: "note that the plumber comes on tuesday" | saved | first run: the model called take_note with `{"day": "tuesday"}`; now the template stage saves it in 6 ms without the model | pass after fix |
| 26.9 | chat: "add tea and 40 to my budget live sheet" | the row, after a yes | first run: the model passed `sheet = "live"`; a sheet name that is part of the file name is now ignored; row 2 written | pass after fix |
| 26.10 | chat: "close spotify in 20 minutes", "what's scheduled", "cancel the spotify one" | scheduled after a yes, listed, cancelled | first run: `at = "in 20 minutes"` refused, and the other two found no tools; after the fixes: "I'll close Spotify at 10:55 AM.", "One scheduled action: Close Spotify, 10:55 AM.", "Cancelled." | pass after fix |
| 26.11 | chat: "work out 12 times 7 in the calculator" | Calculator, 84 | `calculator_show 12*7`: "It's 84, and Calculator shows the same." | pass |

**Also found:** the new note phrases caught "add a note to call mom" in an MCP test; "make, take or add a note" now needs "that" or a colon. Read-back dates from Excel ("2026-11-07 00:00:00+00:00") are now said as dates. Not run: open_notes live (it would show your own Notepad tabs), a scheduled close that falls due while you are away, a real workbook of yours.

## Phase 25: Jarvis as an MCP server

Run on 2026-11-07 with `jarvis serve --no-voice --port 8799` on a scratch data folder and config (with `open_app`, `send_whatsapp`, and `read_file` added to `[mcp_server] tools` on purpose, and `confirm_timeout_s = 6`), driven by the MCP SDK's own stdio client starting `uv run jarvis mcp serve`, and a WebSocket client standing in for a UI.

| # | Command | Expected | Actual | Result |
|---|---|---|---|---|
| 25.1 | `initialize`, `tools/list` | the listed public tools; never `send_whatsapp` or `read_file` | weather, calculate, convert_currency, market_data, crypto_price, web_search, open_app | pass |
| 25.2 | `calculate {"expression": "12 * 7"}` | 84, audited | `{"ok": true, "summary": "84", ...}` in 0.4 s; audit `auto`, `handled_by = mcp:...` | pass |
| 25.3 | `convert_currency` 100 USD to INR | a rate from the free API | "100 dollars is 9,392 rupees." in 0.1 s | pass |
| 25.4 | `send_whatsapp` called directly | refused by the running Jarvis | "Jarvis does not offer a tool called send_whatsapp.", no audit row | pass |
| 25.5 | `calculate {"nope": 1}` | invalid | "Invalid arguments for calculate: expression: Field required", audit `invalid` | pass |
| 25.6 | `open_app paint`, nobody answers | asked naming the client, then no | first run: the API saw the question as "Open Paint" without the client's name, and the refusal said "reply with exactly: Okay, I won't." | **fail** |
| 25.6 (after fix) | same | same | asked as "Claude Code wants to: Open Paint"; after 6 s: "The user did not answer in Jarvis in time, so it was not done." Paint did not open | pass |
| 25.7 | `open_app paint` from a client named Claude Code, answered no over the WebSocket | the question names the client; denied | "Claude Code wants to: Open Paint" (not in the allowlist); "The user said no in Jarvis..."; audit `denied`, `mcp:Claude Code` | pass |
| 25.8 | a call with `jarvis serve` stopped and a stale `bridge.json` | a clear sentence, no hang | "Jarvis is not running, so this tool cannot run..." in 2.2 s | pass |
| 25.9 | the log | each refused private name logged once per process | twice per start (send_whatsapp, read_file); the first run logged them on every call (fixed) | pass |

**Fixed in 25.6:** the question was renamed only for voice; the client's name now travels on the call (`ToolContext.requester`), so every channel and the audit see it, and a test covers the API's copy. Not run: a "yes" end to end (it would open Paint on this desktop; unit tests cover it), and a real Claude Code session (adding a server changes your Claude Code config, which is your call).

## Phase 24: Core on LangGraph and ChromaDB

Run on 2026-11-07 with `jarvis chat` through `scripts/drive_chat.py` on a scratch data folder and config, the real local model (jarvis-hermes3) and Groq.

| # | Command | Expected | Actual | Result |
|---|---|---|---|---|
| 24.1 | start `jarvis chat` | the prompt at once, warm-up in the background | prompt shown; log "Warmed up in 2986 ms" a second later | pass |
| 24.2 | "open calculator" on a fresh data folder | the template stage gives up (index not built), the model opens it | "Router stage template took longer than 150 ms; skipped", then `open_app(Calculator)` by the model, `handled_by = agent` | pass |
| 24.3 | the router stages once the index exists ("open calculator", "open notepad", "volume 30", "mute", "open my report") | template matches for apps, volume, mute; none for a file | template `open_app` / `set_volume` in 0 to 3 ms; "open my report": no match. "open youtube" matched an installed YouTube app | pass |
| 24.4 | "what's 12 times 7" | "84", no model | "84" in 18 ms, `handled_by = arithmetic`, audit row `arithmetic` | pass |
| 24.5 | "remember that my manager is Ravi", then "who is my boss" | saved as a `user` memory, then found by meaning | `remember(about="user")`; "Your boss is Ravi." (no shared word, so through the vectors) | pass |
| 24.6 | data folder after 24.5 | a `chroma` folder, no network | `ld\Jarvis\chroma` created; ChromaDB tests fail any outside connection | pass |
| 24.7 | "compare the pros and cons of rust and go for a web backend" | the cloud answers, `handled_by = cloud` | gpt-oss-120b in 1.0 s, `handled_by = cloud` | pass |
| 24.8 | "explain in detail how public key cryptography works" | local: "key" and "crypto" touch local tool groups | answered locally in 32.6 s (unchanged rule from Phase 13, not this phase) | pass |
| 24.9 | `LLMClient.stream` on the real model: a question, then "please open Notepad for me" | text streams; the call arrives structured with nothing spoken | 49 text chunks, first after 1.4 s (warm); the call: 0 chunks spoken, `open_app {"name":"Notepad"}` | pass |
| 24.10 | Piper `speak_stream` with a silent player, three questions | first audio before the whole reply | 2.8 s vs 3.7 s, 3.6 s vs 5.0 s; a one-sentence reply: no gain | pass, smaller gain than hoped |
| 24.11 | stage times in history | `route_ms`, `llm_ms`, `first_tool_ms`, `tool_ms`, `turn_ms` | all present on every row | pass |

**Needs your hands:** a real voice turn with streaming on (24.10 was measured without playing sound), and "stop" while a streamed reply is playing.

## Phase 22: Remove the page and overlay

Run on 2026-11-05 with `jarvis serve --no-voice --port 8799` on scratch data, driven by a small client.

| # | Command | Expected | Actual | Result |
|---|---|---|---|---|
| 22.1 | read `bridge.json` | the port and a token | port 8799, a 32-character token | pass |
| 22.2 | `GET /health` | 200 with name and version only | `{"name": "jarvis", "version": "1.11.0"}` | pass |
| 22.3 | `GET /`, `/static/app.js`, `/docs` | 404: there is no page | 404, 404, 404 | pass |
| 22.4 | `GET /health` with `Origin: https://evil.example` | 403 | 403 | pass |
| 22.5 | `GET /health` with `Host: evil.example` | 400 | 400 | pass |
| 22.6 | WebSocket with no token, a wrong token, and the right token from a web page | all refused | all three refused at the handshake | pass |
| 22.7 | WebSocket with the token, then "what's 10 + 10" | hello, the events, "20" | `hello`; turn_started, tool_call_started, tool_call_finished, assistant_message, turn_finished; "20" (the first run added the morning briefing offer, which is right for the first command after 6 AM) | pass |
| 22.8 | `serve` after 22.7, with `speak_replies = true` | still running, the answer spoken | first run: **the process died** (exit 139, access violation) while loading Piper for the spoken answer | **fail** |
| 22.8 (after fix) | same | same | still answering `/health` 20 seconds later; the answer was spoken | pass |
| 22.9 | `jarvis serve --no-browser` (an old login shortcut) | starts | starts and prints the new banner | pass |
| 22.10 | `jarvis serve --help` | no browser flag, no overlay command | `--port`, `--no-voice`, `--wake`, `--model`, `--tray` only | pass |
| 22.11 | `jarvis chat` confirmations | y or n in the terminal | covered by 19.2, unchanged code | pass |

**Fixed in 22.8:** the winrt packages ship an old `msvcp140.dll`; loaded first, it made onnxruntime crash the process the first time Piper spoke. Not caused by this phase: voice mode never hit it only because the wake word loads onnxruntime first. `import jarvis` now loads Windows' own copy before anything else (R58), and `tests/unit/test_dll_order.py` fails without the fix.
