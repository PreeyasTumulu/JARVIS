# Changelog

Every phase of Jarvis, newest first. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).

Versions 0.4.0 to 1.8.0 are merged to `main` with green CI, but not tagged: they wait for a hands-on test. Details, test commands, and measurements for each are in [docs/ROADMAP.md](docs/ROADMAP.md); every design decision is in [docs/DECISIONS.md](docs/DECISIONS.md).

## [Unreleased]

The tag v1.38.0 holds everything from 1.30.0 to 1.38.0; the versions between have no tags of their own.

## [2.5.0] - 2027-01-03: Phase 65 (not released yet)

Finishes what it says and what it does.

### Fixed
- **The voice broke off in the middle of a sentence** and went on a moment later, most of all after opening an app (ADR-204). It paused as soon as it heard anything, its own echo too; its sound was handed to Windows in pieces that came too late on a busy PC; and a sentence with a colon was made in two halves. Now it only stops for what is meant for it, and Windows gets each sentence as a whole. Answers also begin 0.2 s sooner.
- **No language model after a restart of the PC** (ADR-205). When Ollama is installed and not running, Jarvis starts it.
- **Tasks with several parts** (ADR-206): "write Dear team, and then insert the date from the Edit menu" is done one part after the other, each planned for the window as it is by then. It no longer writes its own words into your text, says "I got stuck" when everything is done, or presses Close tab or Minimize on its way. When one part cannot be done, it says which ones are.
- "Go to the Notes tab and write ..." in one app: the second half was lost, and Jarvis said "Done.".

### Changed
- "Go to the end", "select all the text", and "delete everything" in a text need no model. They are keys, and only with the cursor in a text.

### Added
- `scripts/merge_check.py` says whether every check of a branch is green and newer than its files. "Model check" had been red from Phase 56 to Phase 64, and nobody saw it.

## [2.4.0] - 2027-01-02: Phase 64 (not released yet)

Better ears: a second speech model, and the rules as the judge between the two.

### Added
- **"Hear me better"** (ADR-203) fetches a second ear for English (489 MB, after your yes). Of commands read aloud by people, 93 of 100 are right instead of 87, and with others talking in the background 78 instead of 66 ([benchmark](docs/benchmarks/ears.md)). It takes about 1 GB of memory, so it is off until you ask. "Go back to the old hearing" undoes it.

- [STACK.md](docs/STACK.md): every part of Jarvis, why it was chosen, what else there is, and its licence, with a new diagram. What may not be sold is in RISKS.md (R124).

### Changed
- Words of your own can stand for several steps: "when I say work time, open Notepad and play some music". Only one step went the quick way before, and the model had to read the rest. Each step still asks when it would ask by itself, and your no ends the rest.
- "Forget movie time" ends such words by rule. It asks first, as before.
- Several times in one sentence: "remind me to call Mom at 6 and at 8", "wake me up at 6 and at 7",
  "every day at 9 and at 5 pm", and "a timer for 5 minutes, 10 minutes and 15 minutes" set each of
  them, with its words. Before, the second reminder said only "at", and the timers became one of 30
  minutes.
- "How much battery do I have left" is answered with the battery alone, and disk space and memory the
  same way. "What's 15% of 2,40,000", "what's the date next Friday", "open downloads and documents",
  and "the time in London and in New York" need no model.
- Large models are written to the disk as they arrive, and no longer held in memory first.

## [2.3.0] - 2027-01-02: Phase 63 (not released yet)

Your apps, each as well known as Claude's.

### Added
- **About 300 commands inside fifteen apps** (ADR-202), all without the language model: Word, Excel, PowerPoint, Google Docs, Sheets, Slides, Meet, and Maps, YouTube, Gmail, Zoom, Teams, Spotify, VS Code (and Cursor, Windsurf, Antigravity), and File Explorer. "Make this bold", "go to slide 7", "mute me" from behind another window, "directions from home to the airport", "search the project for login", "new folder".
- **Teach Jarvis an app yourself,** with a small file and no code ([APPS.md](docs/APPS.md)).
- **Training examples** from the same files, for who wants to teach a small model (`scripts/app_examples.py`).
- "Save" and "save my work" press Ctrl+S.

### Fixed
- "Open Google Maps" opened google.com.
- With the cursor in VS Code's terminal, "make a new file" and most other commands went to the shell.
- "Read my emails" and "check my unread mail" went to the model.

## [2.2.0] - 2027-01-02: Phase 62 (not released yet)

Sooner: fewer rounds of the model, better searches, and a model that has read its rules.

### Added
- **Questions for the web are searched for at once** (ADR-200): "who won the match yesterday", "google best laptops for students", "what's the price of a PlayStation". Before, the model first had to choose a tool.
- **A better search** (ADR-199): Keenable first, then the old one, then Wikipedia. With 16 questions it found the answer 16 times in 0.4 s; the old one 13 times in 3.3 s. Change the order or leave one out with `engines` in the settings.
- **Numbers in words** (ADR-201): "five hundred fifty-four times twelve point five", "two thirds of a cup", "half of 50", "an hour and a quarter".
- **A setting `reasoning`** for a model of your own that thinks before it answers.

### Changed
- **The turn ends when the work is done** (ADR-198). The model used to put "Timer set for ten minutes." into words of its own, which took two to four seconds more.
- **No tools for words and made-up texts** ("what does ubiquitous mean", "tell me a story"): the answer comes sooner.

### Fixed
- **The model never saw Jarvis's rules when it was offered tools** (ADR-197). Hermes 3 brings a template along that shows one or the other. It now reads both, and orders hidden in a web page were followed 0 times of 8 instead of 5. Your model is mended at the next start, without a download.
- "Stop", "never mind", and "that's all" with nothing to stop went to the model.

## [2.1.0] - 2027-01-02: Phase 61 (not released yet)

Tried hard: what people really say, in every wording that came to mind.

### Added
- **Two requests in one sentence** ("open Notepad and mute the sound"), each with its own question if it needs one (ADR-192).
- **What people say around a request** does not change it any more: "um", "please", "I want you to", "right now" (ADR-192).
- **About a hundred everyday requests without the model** (ADR-193): alarms that ring, reminders that come back ("every weekday at 9"), "snooze", "shut down in an hour", units ("10 km in miles"), the time in other cities, how many days until a date, the weather at the weekend, the last download or screenshot, a private window, the window before, closing only this window, signing out, full screen, and the pages of Windows settings.
- **"Tell Ravi I'm late"** and "did Ravi reply".
- **A short question for what you left out:** "set a timer": "For how long?"
- **"Empty the recycle bin"**, which says how much goes and always asks.
- **The phone does more by itself** (ADR-194): times in every wording, "what's my battery", "louder", "mute", and it says what is missing in "set a timer".
- **GitHub tries the phone app on seven versions,** from Android 8 to 17 and on a tablet: in large letters, sideways, on a small screen, with a PC that goes away, and after a restart.

### Fixed
- **Spoken times were read wrongly:** "half past six tomorrow" was nine, "7 in the morning" was nine, "twenty to eight" was eight. One reader now does all of them, and says when it does not know.
- **"Stop the alarm"** ended the one that rang and every one to come.
- **Files with recovery codes or private keys in their names** are among those Jarvis never opens or reads.
- Later commands said "at tomorrow at 9 AM".
- **A fact you told it was kept in your own words** ("I prefer tea"), which the model could take for its own. It is now kept as a fact about you.
- "Good morning" ended in two questions at once, and "no thanks" went to the model.
- **Nothing that is broken keeps Jarvis from starting** (ADR-195): a damaged, cut, or old database, a damaged certificate for phones, or a settings file saved by Windows in its own way.
- **A mistake in the settings is said in a window** when Jarvis starts without a console. Before, it was simply gone.
- **One error no longer ends the work beside the commands.** A database that was locked for a moment ended all reminders until the next start, and could end a daily alarm for good.
- **Saving that failed took everything after it along:** it said "saved", and was gone at the next start.
- **Anybody in the same Wi-Fi could keep your phone out** with twenty silent connections, and hanging up on the phone left the PC thinking about the old question.
- **What you say right after "Hey Jarvis" is understood better, and in half the time** (ADR-196): 0.7 s instead of 1.3 s. Before, the end of the name was now and then taken for a word.
- **"Hey Jarvis" works while Jarvis is talking.** It stops and listens.
- On the phone, a card stays for as long as reading it takes, also with the sound off, and a busy app is not pressed twice.
- **A long message was cut in the question before it is sent,** and with large letters the buttons were off the screen. Now it scrolls, and you see all of it (ADR-194).
- **More than twenty further payment, bank, and trading apps** are among those Jarvis never works in on the phone.
- The phone waited a fixed time for a slow app and asked the model again. Now it waits until something has changed.
- When Android ended Jarvis, its page said that all was well. Now it says what to do.

## [2.0.0] - 2027-01-02: Phase 60 (not released yet)

Ready for people who do not know it yet.

### Added
- **A website** of one page in `site/`, where Jarvis's notch works on the page itself (ADR-189). It is published only when the owner switches it on.
- **Signing, ready to switch on:** the installer through SignPath Foundation, the Android app with a key of its own (ADR-188, [SIGNING.md](docs/SIGNING.md)).
- **[PRIVACY.md](docs/PRIVACY.md):** every service Jarvis can talk to, when, and what it gets.
- **[Six first issues](docs/FIRST_ISSUES.md)** for whoever wants to help, and the script for a [two-minute video](docs/DEMO.md).
- A release attaches the signed Android app by itself, next to the installer.

### Changed
- One [test list](docs/TESTLIST.md) for Phases 52 to 60, in parts of 10 to 20 minutes.

### Fixed
- **The link to the phone, looked at again** (ADR-190): nobody can hold a connection open without sending anything, a linked phone cannot ask for an answer without an end, and a code that nobody scanned closes the door behind it.
- **The small language model, which PCs without a good graphics card get, asked you your own question** and waited two minutes for the answer. It also told jokes twice, talked about its tools, and counted search results instead of answering (ADR-191).
- **The phone took its own taps for yours and stopped** at the first one. Android reports them as touches. Only a touch that comes from the touchscreen counts now.
- **On a slow PC the app of a longer request did not open early,** because it waited for two looks at the words. One is enough once a few more words follow.

## [1.46.0] - 2027-01-02: Phase 59

The notch, complete, and a phone that helps itself when nothing else can be reached.

### Added
- **What goes on around you, in bubbles beside the notch** (ADR-185): the song that plays, downloads and copies with how far they are, an appointment that begins within ten minutes, and a microphone that is off. A click on the music pauses it, a click on an appointment opens its video call, a click on the microphone turns it on again.
- **Drop a file on the notch.** It opens when you carry a file to the top of the screen, and then offers to sum the file up or send it to your phone. Within ten minutes "this file" means that one.
- **"Show the lyrics"** puts the line that is being sung beside the notch. Off until you ask, because the song's name then goes to LRCLIB.
- **"Turn off Bluetooth", "turn off Wi-Fi", "mute my microphone", "take a photo"** (ADR-186). Wi-Fi off and a photo ask first.
- **The phone without a network** (ADR-187): a small model of its own, Gemma 4 E2B, fetched once and only when you press the button. It answers questions and does tasks when neither your PC nor another model can be reached. What only your PC knows it does not guess.
- "What time is it" and "what day is it" are answered by the phone itself, and its speech pack can be fetched from the app, so that it hears you with no network.
- GitHub tries all of it: a file dragged from Explorer, a real copy and download, music in a browser, and an Android 14 phone in airplane mode with the real model.

### Fixed
- **A file let go on the notch got lost** when Windows hid the picture of the file while it was carried: the notch took that for the end and closed. It stays open now until the file is there.
- **A download showed no progress** while the browser was still writing it, because the folder's listing gives the old size of such a file.

## [1.45.0] - 2027-01-02: Phase 58

Your phone and your PC, linked.

### Added
- **"Link my phone"** shows a code on the PC. The phone app scans it, asks you once, and is linked (ADR-184). "Which phones are linked" and "unlink my phone" work too, and the tray has an entry for it.
- **Questions you ask the phone go to the PC:** its model, its memory, its calendar. "What's on my calendar tomorrow" and "remember that my locker code is 42" work from the phone. Only things that change nothing and need nobody at the PC run that way.
- **Tasks on the phone think on the PC's model,** and know what Jarvis remembers about you when it matters for the task.
- **Away from home** it works over Tailscale: the code holds that address too, and the phone uses whichever answers.
- GitHub starts an Android 14 phone for every change, links it with the real server, asks it something, and lets it do a task.

### Changed
- The phone no longer needs Ollama opened to the whole network. The link has a key of its own for every phone.

## [1.44.0] - 2027-01-02: Phase 57

An installer for everybody: one file, no terminal, no administrator.

### Added
- **`JarvisSetup-<version>.exe`.** It fetches Python and the packages into Jarvis's own folder, puts Jarvis into the Start menu, and starts it with Windows if you leave that ticked (ADR-181). Removing it in Windows Settings takes all of it away and asks about what Jarvis remembers.
- **A first start that looks at the PC,** offers the models that fit it, and fetches everything after one button (ADR-182). Jarvis listens and works before the large model is there, and says so when a question has to wait.
- **Updates:** once a day Jarvis looks for a new version, says so once, and installs it after "update yourself" or a click in the tray (ADR-183). "Which version are you" and "are you up to date" work too.
- `jarvis quit` asks the running Jarvis to leave and waits for it. "Settings file" in the tray opens your own settings.
- GitHub builds the installer, installs it on a Windows that has never seen Jarvis, uses it, updates it while it runs, and removes it again. With every release it puts the file there by itself.

### Changed
- When Ollama cannot be reached, an installed Jarvis says why: the model is on its way, did not arrive, or was not wanted.

### Fixed
- **Without a key for a cloud model, public questions failed** with "Something went wrong on my side" instead of being answered by the local model. The installer's check on GitHub found it: it is the first Jarvis that ever ran without a key.
- **On a PC without a microphone** Jarvis tried to start its voice again and again, which also stopped the first question you typed. Now it says once that it works without voice.

## [1.43.0] - 2027-01-02: Phase 56

Several things at once: you do not wait for Jarvis any more, and it does not wait for you.

### Added
- **Longer tasks go on in the background.** Give the next command while one runs, and it steps aside and carries on. "What are you working on" lists them, "stop the flights task" ends one (ADR-176).
- **You can talk while Jarvis talks.** It pauses the moment you begin. "Stop" or a new command ends its answer; anything else was not for it, and it goes on (ADR-177). Only where Windows takes the PC's own sound out of the microphone, and with the Piper voice.
- **One request for several apps:** "copy the total from Excel and write it in Notepad" (ADR-178). You see every part and say yes once. What is sent to a person still asks by itself.
- **The app opens while you are still talking:** "open Notepad and write ..." (ADR-179).
- **"Show me how to make this bold in WordPad"** and "where is the Save button in Paint": the orb points, you press (ADR-180).
- The Windows check points at a menu in Notepad, and looks whether the app was open before the sentence was over.

### Changed
- What needs the mouse, the keyboard, or the window in front still goes one after the other, so two tasks never type into each other.

### Fixed
- **A question you typed survives a microphone that is unplugged.** Before, the voice took the answer down with it.
- **Jarvis's own words, heard back by the microphone, no longer cost a slow second look,** during which it missed "Hey Jarvis".

## [1.42.0] - 2027-01-02: Phase 55

The first hello: who starts Jarvis for the first time sees what it is and what to say.

### Added
- **The hello:** the screen goes dark for five seconds, a dot wakes up in the middle, becomes the orb, says hello, and flies up to its home (ADR-175). Once, and never over a film or a game.
- **Three things to try,** one after the other, in the notch: "What time is it?", "Open YouTube", "Set a timer for one minute". Each is ticked off when it has really happened. None needs the language model, and Skip ends it.
- **"Show me around"** plays it again. "What can you do" and "help" say it in two sentences and show the three things.
- **Light around the screen while Jarvis listens:** it pours out of the notch, runs along both sides until it meets at the bottom, breathes with your voice, and drains back (ADR-174). `[notch] edge_light = false` switches it off.
- The Windows check starts Jarvis as somebody who has never seen it.

### Changed
- "Learn my voice" is offered after the three things, and not in the first second.

## [1.41.0] - 2027-01-02: Phase 54

Hindi and Hinglish: say it the way you would say it to a friend.

### Added
- **"Notepad kholo", "volume thoda kam karo", "paanch minute ka timer lagao", "Ravi ko message bhejo ki main late hoon":** typed or spoken, in Latin or Hindi letters. The everyday ones need no model (ADR-173).
- **Everything else in Hindi** is put into English by the model on this PC first. Such a request never goes to a cloud model.
- **A second, small ear for the microphone.** "Understand Hindi" asks, fetches 32 MB once, and from then on Hindi is heard next to Whisper. "Stop understanding Hindi" deletes it.
- **English stays English,** also with an Indian accent: the second ear counts only for a whole Hindi command, or for real Hindi that Whisper could make nothing of.
- **Heard a little wrong is still right:** "brideness badhao" is matched by its sound with "brightness badhao".
- `scripts/benchmark_hindi.py` measures it on GitHub with computer voices and recordings of people.

### Changed
- The notch shows Hindi letters as they sound, for example in a song title. Its font has none, and they were boxes before.

## [1.40.0] - 2026-12-30: Phase 53

Your voice: five sentences, and without a key Jarvis listens only to you.

### Added
- **"Learn my voice":** you read five sentences from the notch, in about half a minute. Jarvis offers it at the first start, and it is in the tray menu too (ADR-172).
- **Hands-free is only for you.** Somebody else's "open Notepad" does nothing. After "Hey Jarvis" from somebody else the notch says that it did not sound like you (ADR-171).
- **A spoken yes has to be yours.** When Jarvis is not sure it asks once more, and then only the screen counts. Anybody may say no, and anybody may say stop.
- **The talk key works for anybody at the PC,** as before.
- **It gets better with use.** Commands that surely were yours are added to what it knows, up to forty.
- **"Hey Jarvis" learns too:** four of the five sentences begin with it, and the wake word is trained on them in the background. A result that is not better is thrown away.
- **"Forget my voice"** deletes it with its recordings. Everything stays on this PC.
- `scripts/benchmark_voice.py` measures it with real people on GitHub, `scripts/your_voice_selftest.py` with two computer voices on your PC.

### Changed
- While you type by voice, what somebody else says in between is left out.
- The first "learn my voice" fetches one file of 26.5 MB from Hugging Face. Its checksum is compared, and nothing else is accepted.

## [1.39.0] - 2026-12-30: Phase 52

Your names: Indian names, said the way you say them.

### Added
- **Names from WhatsApp and your contacts:** Jarvis listens for the people around you. It takes the names WhatsApp shows on this PC and those in your contacts. They stay on this PC (ADR-169).
- **By sound:** "Laxmi" is Lakshmi, "Gautam" is Gowtham, and names written in Hindi or Telugu letters are found too.
- **A second listen** when a command names somebody Jarvis does not know, with the nearest names in mind. Other commands are heard once, as before.
- **"Did you mean Karthik?"** when it is not sure, for chats, messages, calls, and email. Your answer is remembered, and so is "no, I meant Karthik" (ADR-170).
- **"Learn my WhatsApp names"** scrolls through your chats once, opens none, and remembers all of their names.
- `jarvis names` shows, adds, teaches, and forgets names. `[contacts] learn_names = false` switches the learning off.
- `scripts/benchmark_names.py`: 40 Indian names with two Indian voices, against made-up chats.

### Changed
- **"Call Karthik" is no longer heard as "Kolkartik".** The names were a bare list at the end of Whisper's hint; now they stand inside commands.
- Dictation knows the names of the people you had to do with last. A name you correct by hand in a dictated text is not learned yet.
- A sentence that names one of your people never goes to a cloud model.
- When Jarvis asks you to choose by voice, "not Ravi" no longer chooses Ravi, "Ravindra" no longer chooses Ravi, and "the other one" is the second.

## [1.38.0] - 2026-12-30: Phase 51

The Claude desktop app by voice.

### Added
- **Its modes:** "open chat mode" and "go to code mode" press the switch at the top of Claude and look whether it changed. "Core mode", as speech recognition often hears it, is code mode (ADR-167).
- **Its chats by number or name:** "open the second chat", "open the second pinned chat", "next chat", "open the chat about the trip". Without "pinned", the pinned ones are not counted.
- **A chat is a tab too:** "open recent, second tab", "open the trip tab", and "next tab" mean Claude's chats while you look at Claude.
- **A new tab:** "switch to new tab" in Claude opens a new chat, or a new session in code mode.
- **Remote Control:** "turn on Remote Control" asks once, then presses the session's own switch and "Turn on" in the question that Claude asks after it, and says whether it is on. Turning it off never asks.
- **Claude's own microphone:** "type" with Claude in front turns on its Dictate button. "Stop typing" and "send it" end it, and those words are taken out of the box again (ADR-168). `[claude] microphone = "jarvis"` keeps Jarvis's own.
- **Its side menu:** "open the projects tab", "click the search button", "open your library", "open my scheduled", Explore, Plugins, More, and New. Also the sidebar, models, incognito, stop, and voice call, by name.
- **Its panels:** "open the activity panel" and "close the activity panel", and the same for the side panel. Jarvis looks whether it happened.
- **"How much usage is left?"** tells you what is left of your 5-hour limit and of your weekly limit, and when each one resets. You can ask from any window.
- **A dialog in front:** Jarvis says which question Claude is asking when nothing behind it can be used, and "close the dialog" leaves it without choosing anything.

## [1.37.0] - 2026-12-30: Phase 50

The notch works with you: the next three of the eight motion demos.

### Added
- **The orb leaves to do it:** when Jarvis clicks, chooses, or drags something in an app, the orb flies out of the notch to that place, presses, and comes home with the answer. While Jarvis types it rides along with the text (ADR-166).
- **Live steps:** a job of several steps shows them in the notch as they happen, with what is done, what runs, and what is still to come, and at the end "All four done in six seconds". This works for a task in an app, modes, tidying up a folder, and every request that takes several tools (ADR-165).
- **Undo:** a button beside the answer, for at least six seconds, when all of the request can be taken back. "Undo that" now takes back the whole request too, not only its last part.
- **Hold to say yes:** what cannot be undone (delete, forget, uninstall, buy) is confirmed by holding the button for a second, in the notch and in the chat window. A tap does nothing, and letting go early empties it. A spoken yes still counts, and by voice Jarvis now says "This cannot be undone" before you answer (ADR-164).
- `[safety] hold_to_confirm` names more tools to hold, for example `["send_email"]`. It can only add.

### Changed
- Questions about something final say so: "This cannot be undone" where Jarvis knows, "You may not get this back" where it goes by the name of a button.
- The old pointer, a ring that appeared beside the control, is gone. The orb takes its place.

### Fixed
- "Undo that" after "volume to 30 and mute it" brings back the old volume too, not only the sound.
- Jarvis looks again at which box has the cursor, and that it is not one for a password, right before it types.

## [1.36.0] - 2026-12-30: Phase 49

The living notch: the first three of the eight motion demos, in the real thing.

### Added
- **Liquid:** the notch falls out of a small lip at the top of the screen as a drop, opens, and is swallowed again when it is done. Everything moves on springs, so nothing jumps when you interrupt (ADR-161).
- **Drops:** up to three timers and the notetaker split off the panel, hang beside it, and flow back when they are over. With more than one timer each shows its name.
- **Pictures:** while a tool works, the dots of the orb form a letter, a clock, a folder, a magnifier, and so on, and a check mark when it worked (ADR-162).
- **Buttons** lighten under the mouse and give way when pressed.
- `[notch] lip`, `motion`, and `graphics`. With Windows' Animation effects off, nothing moves.

### Changed
- The notch is drawn on the graphics chip with Direct3D 11, at the speed of your screen, for a third of the processor time it took before. It needs about 50 MB more memory. Without a graphics chip Windows' software renderer draws the same, and Pillow is the last fallback (ADR-160).
- `[notch] fps` is 0 by default, which follows your screen.
- When Jarvis thinks for longer than you need to read your own words, the panel closes around the orb.

### Fixed
- A question that had waited behind another one took clicks the moment it appeared. Now you have the same 0.6 seconds as with the first.
- "Hey Jarvis, what's the date today?" in one breath now and then took 3 to 4 seconds instead of one. Whisper was busy with the last bit of the word "Jarvis" (ADR-163).
- "What's the date today?", misheard as "What's the date to date?", was answered with a date from 2023 that the model had found on the web. Jarvis now knows it as the same question.

## [1.35.0] - 2026-12-29: Phase 48

Everyday work. The fourth step of the [comparison with Skydive](docs/research/skydive-gap-2026-12.md).

### Added
- **Files:** "move the screenshots from Downloads to a new folder called Shots", "rename my resume to Resume 2027", "tidy up my Downloads folder", "make a folder called Trips". Jarvis asks first, overwrites nothing, and "undo that" puts everything back (ADR-157).
- **Excel:** "what is the total of Amount by category", "sort by Amount, highest first", "highlight the duplicates in Name", "show where Planned and Actual are different", "make a pie chart of Amount by Category". Jarvis never saves the workbook, and "undo that" takes its last change back (ADR-158).
- **New emails:** "email Ravi that I'll be late" opens Gmail with everything filled in. Jarvis reads the page out, and only your yes sends it (ADR-159).
- **Calendar:** "schedule a meeting tomorrow at 4" and "move the dentist to Friday at 5" in Google Calendar, in the same way.
- **Email addresses in the contact book:** "Ravi's email is ravi at example dot com", `jarvis contacts email`, and from imported vCards. A contact no longer needs a phone number.

### Fixed
- A choice in a drop-down list that was already open could show in the window without reaching the app, and Jarvis called it done.
- An empty box on a web page is no longer read as its own label.

### Not tested
- Gmail and Google Calendar with a real account. The checks use practice pages with the names that Google is said to use. When Jarvis cannot read the real page, it says so and leaves the button to you (R103).

## [1.34.0] - 2026-12-29: Phase 47

It sees what it did. The third step of the [comparison with Skydive](docs/research/skydive-gap-2026-12.md).

### Added
- **It looks whether a step did anything:** "I clicked Refresh, but I see no change" instead of "Clicked Refresh". A task says "Done" only when the window changed (ADR-153).
- **Switches, lists, sliders, and boxes:** "in Settings, turn on night light", "set the language to Hindi", "in Paint, set the width to 800". What is on already stays on (ADR-154).
- **Right click, double click, and drag:** "right click Milk", "double click Bread", "drag Eggs to the Done list".
- **Several with the same name:** "the second Save", "Save in Work address", or a question when it is open.
- **One step in a window without the model:** "on this page, choose Express delivery", "put the calculator in scientific mode" (ADR-155).
- **Any wording, when the window is named:** "in Word, make everything double spaced", "mute the sounds in Practice", "on this page, my city is Chennai". Jarvis goes by the windows that are open instead of a list of verbs (ADR-156).
- Tasks in real windows, scored by what the windows show, and a quick check of single steps (ADR-152).

### Changed
- Several steps in one app go straight to the task runner. Offered all its tools, the model did the first one and stopped.
- Typing that never arrives is said, also in apps that do not show their text.
- A rule may take 500 ms instead of 150 before it is skipped, for a PC that is busy.

### Fixed
- Typing in a dialog of the app, such as "Replace with:" in Notepad, was stopped as if another program had come to the front.
- In a browser Jarvis often saw no page at all, because it lists the page only a moment after the first question.
- Menus that open as windows of their own were not seen, and the entries of a drop-down list neither.
- "Again" right after a plain answer could repeat an older step.
- In older apps the entries of an open menu and of a drop-down list were not found, and a button that opens a dialog held Jarvis up until the dialog was closed.
- The menus of Notepad and other older apps never opened, although Jarvis said so.
- A click with the mouse could land in another program's window that lay on top. It is now refused.
- A plan of the model that repeats the same steps is no longer carried out.
- "Replace All" was reported as if nothing had changed, because only the window behind the dialog did.
- In Paint's size dialog, what was typed could not be read back, and the second box sometimes stopped with "Paint stopped being the active window".

## [1.33.0] - 2026-12-29: Phase 46

What you mean. The second step of the [comparison with Skydive](docs/research/skydive-gap-2026-12.md).

### Added
- **Follow-ups without a model:** "again", "a bit more", "too loud", "the other way", "undo that", "the second one", "the one about sales", "close it", "call her", "and tomorrow?" (ADR-147, ADR-148).
- **Corrections:** "no, in Chrome", "not lofi, jazz", "make it ten". Said while a task runs, it changes the task instead of waiting for its end. Said to a question ("no, to Mom"), it is a no and Jarvis asks again with the change (ADR-149).
- **"Continue"** goes on with a task you stopped, and does not repeat what was already done.
- **One short question instead of a guess** when "it" could be several things or nothing (ADR-149).
- **From now on:** "use Chrome for web pages", "use Spotify for music", "my city is Pune", "by editor I mean VS Code", "when I say work time, open Notepad". The rules that answer without a model follow them too (ADR-150).
- **What you look at:** "what is this page about", "sum this up", and "explain this", which also sees the text you marked.
- Three lists of sentences with the right answer for each, and a check of what is left with the real model on GitHub (ADR-151).

### Changed
- A sentence that says all there is to say keeps its own meaning, whatever came before.
- "Cancel that" right after a timer or a reminder cancels it.
- The phases planned as 46 to 52 are now 47 to 53.

### Fixed
- Closing Jarvis could hang, and use a whole processor core, when a background task had finished a moment before.
- "Open that file" with no file mentioned before could open one that nobody meant. Now it is the file you selected, or a question.

## [1.32.0] - 2026-12-29: Phase 45

Your browser, properly. The first step of the [comparison with Skydive](docs/research/skydive-gap-2026-12.md).

### Added
- **Videos on YouTube:** "play the second video", "play the video about black holes", "play lofi beats on YouTube", "search YouTube for jazz and play the first one" (ADR-144).
- **The player:** "go back 30 seconds", "skip ahead a minute", "full screen", "turn on captions", "mute the video", "play it at 1.5 speed", "start over", "next video" (ADR-145).
- **Tabs by name:** "go to the Gmail tab", "go to the last tab", "close the YouTube tab" (asks first), "open a new YouTube tab" (ADR-143).
- **The site in front:** "search for red shoes" uses the search box of the site you look at (ADR-146).
- The full comparison with Skydive, and the order to close the gaps in.
- A check of these tools on the real YouTube, on GitHub's Windows machines.

### Changed
- **"Open YouTube" is a tab in your default browser**, also when Chrome put YouTube in the Start menu as an app. The same for Gmail, Drive, Docs, Sheets, and Slides. "Open the YouTube app" opens the app (ADR-142).
- "Go to YouTube" goes to the tab that is open.
- The phases planned as 45 to 51 are now 46 to 52.

### Fixed
- "Close YouTube" could have closed the whole browser window when its tab was in front.

## [1.31.0] - 2026-12-28: Phase 44

Your apps by voice: WhatsApp, Brave, Spotify, and Claude without the mouse, and your own list of apps that need no question. Opening a WhatsApp chat, sending in it, and Claude's folder question are tested with fakes only and wait for your hands.

### Added
- **Your apps:** a panel in the chat window with two switches for every installed app: open without asking, and click and type without asking. "Open all freely" does the first for all (ADR-137).
- **WhatsApp chats in the desktop app:** "what's new on WhatsApp", "open the chat with ...", "read this chat", "reply I'll be there". It reads back the chat and the words, and sends only after your yes (ADR-136).
- **"Send it"** at the end of typing by voice reads your message back and sends it after your yes (ADR-139).
- **A new Claude session on a project:** "open Claude, switch to my portfolio project, and start a new session" (ADR-138).
- **The window in front:** "scroll down", "scroll to the bottom", "click Reply", "press Control S", "go back", "refresh the page", without naming the app (ADR-139).
- "Open a new tab and search for ..." is one request, in the browser you name or your own (ADR-135).

### Changed
- **"Open" switches to an app that is open** instead of starting it again. "Open a new window" makes a second one (ADR-135).
- WhatsApp's window is read in 0.2 seconds instead of 8.5 (ADR-133).
- Spotify opens without asking.
- When Jarvis asks about an app, it says that the app is not on your list.

### Fixed
- **"Open Claude"** was heard as "open cloud" and found nothing (ADR-134).
- A nickname that two contacts share took the first one. Jarvis asks which one now.
- A chat name the model made up is not used (ADR-136).
- **Jarvis crashed** when the microphone dropped out while it was speaking (ADR-140).
- On a new PC, "what time is it" and the like went to the model until the list of apps was read (ADR-141).

## [1.30.0] - 2026-12-28: Phase 43

Hands-free: switch it on once and just talk. Tested on a real laptop with synthetic voices, the real Hermes 3 8B, and in first real use, which found the browser tabs and the hidden windows (docs/HANDTESTS.md). How well it tells your commands from talk with other people is still to be measured with your own voice (docs/ROADMAP.md, Phase 43).

### Added
- **Hands-free listening:** say "start listening" once, then just say what you need, without a key or "Hey Jarvis". Jarvis tells commands from talk with other people on your own PC, and forgets what was not for it. Off by default; the tray and the notch show it (ADR-127).
- **Typing by voice:** "type", then everything you say is written where your cursor is, until "stop typing" (ADR-128).
- **"Improve my prompt":** rewrites the prompt in the text box you are in, for Claude, ChatGPT, or any other. Ctrl+Z brings yours back (ADR-129).
- **Browser tabs:** "open a new tab in Brave", "next tab", "previous tab", "reopen the closed tab", "close this tab" (asks first), in your own browser (ADR-132).
- "Ten plus ten" goes into Calculator when Calculator is in front, and "type buy a pen in Notepad" types it there.
- `scripts/hands_free_selftest.py` and `scripts/benchmark_addressee.py`: the listening, measured with real speech and with 352 written sentences.

### Changed
- **What Jarvis opens comes to the front:** apps, pages, files, folders, settings, notes, and consoles used to open behind the window you were in (ADR-131).
- Brave opens without asking, like Chrome and Edge.
- Hands-free commands wait for each other instead of ending the one before.
- `docs/PLAN.md` has the phases from 43 to 50, and `docs/RESEARCH.md` what is known about how Skydive is built.
- Ollama is reached at `127.0.0.1` instead of `localhost`, which saves about a quarter of a second on a first request.

### Fixed
- "Open a new tab in Brave" switched to Brave and called that done. There was no tool for tabs, so the model took the nearest one.

## [1.29.0] - 2026-12-27: Phases 33 to 42

Phases 33 to 42. This tag also contains 0.4.0 to 1.22.0, which were never tagged themselves. The new features are tested on a real Windows desktop in CI, with Windows' own voice and the real Hermes 3 8B (docs/HANDTESTS.md); your voice, a real call, and the phone are still to come (docs/PLAN.md section 8).

### Added
- **The notetaker** (`Ctrl+Alt+N`, "take notes", the tray): both sides of a call or meeting become a summary, action items, and a transcript in your Documents folder, all on your laptop (ADR-118). Ask about them afterwards with `meeting_notes`.
- **Hands-free dictation:** tap `Ctrl+Alt+D`, talk, tap it again. Live words in the notch. "Scratch that", your own vocabulary (`[dictation] words`), and snippets (ADR-117, ADR-119).
- **`jarvis shortcut`:** `Ctrl+Alt+O` opens Jarvis from anywhere and starts it when it is not running.
- **Everyday requests without the model:** the time, timers, reminders, windows, weather, calendar, currency, site searches, messages to your contacts (ADR-121).
- **The notch:** a small panel at the top of the screen with what Jarvis hears and does, the reply, Yes and No for a confirmation, and a countdown for timers. The orb shows the state by its shape: a sphere, three orbits while thinking, a ring while waiting for you. `jarvis notch demo` plays every state, `[notch]` configures it (ADR-110).
- **`operate_app`:** "in Paint, make the canvas 800 by 600". The local model looks at the window and plans the steps, and Jarvis carries them out (ADR-124). One yes covers ordinary steps in that app; risky ones still ask. Touch the mouse or a key and it stops (ADR-111).
- **Everyday controls:** arrange windows, dark mode, keep the PC awake, battery and load, Settings pages, sleep, restart, and shut down (ADR-112).
- **Modes:** "start study mode" sets apps, volume, brightness, theme, and a focus session together, and "I'm done studying" puts them back (ADR-112).
- **Jarvis for Android** (`android/`, 0.1.0 preview): a floating orb that does tasks in your apps by voice, with its own safety rules and a CI build of the APK (ADR-113).
- `docs/PLAN.md`: the plan from here to 2.0, with Gizmo and Skydive compared feature by feature. `docs/ORB.md`: the orb's recipe.

### Changed
- **Speech recognition is several times faster** at the same accuracy: Whisper looks at what you said instead of a fixed 30 seconds, starts while you are still talking, and checks itself when it is unsure (ADR-115, ADR-116).
- **Notifications are never hidden by a made-up name:** `read_notifications` filters by a person only when you named one (ADR-126).
- **Two-part requests are finished:** "read my notifications then search the web for what they mention" reads first and then searches, after your yes. Several steps in one app go to `operate_app`, "reply to ... email" never offers WhatsApp, and "what's in my notes" means today (ADR-125).
- **Recording starts with the key,** not after the beep, and "Hey Jarvis, open Notepad" works in one breath.
- **`jarvis serve` answers its keys first** and loads the models behind them (ADR-120).
- Dictated text over 24 characters is pasted at once instead of typed letter by letter (before: over 200).

### Fixed
- The microphone is opened again until it works after sleep or a pulled plug. Before, one failed try left "Hey Jarvis" deaf until the next key press.
- A key press without a microphone says so. A dictation that has nowhere to go waits on the clipboard.
- Two Jarvises started in the same second no longer trip over each other, and a database that is busy is no longer taken for a damaged one and moved aside.
- Clicking and typing work in an app's own dialogs ("Save as", "Replace"), which were invisible to Jarvis before.
- "Resume the song", "read my screen to me", "what's the day today", "anything booked for Friday", and "has anybody tried to reach me" find their tools.
- **Small talk and unclear requests are fast again.** They were offered all 101 tools, more than the local model can read, so the prompt was cut and the answer was slow and often wrong (ADR-123). Long emails in the conversation can no longer push the system prompt out either.
- Some long dictations took over a minute, because Whisper retried a clip it could not make sense of up to five times.
- Reminders and Claude Code announcements use the voice that is running now, also after voice was restarted.

### Security
- Pressing Enter in a browser while working through a task asks first.
- Ctrl+C is never sent to a terminal when copying a selection.

## [1.22.0] - merged 2026-11-07, not tagged: Phases 19 to 32

### Added
- "Make this shorter", "fix the grammar", "translate this to Hindi": the text you selected in any app is rewritten by the local model, shown to you, and pasted over the selection after a yes (ADR-108).
- The local model is loaded when Jarvis starts and kept while it runs, then let go when Jarvis stops, so no command waits about 15 s for it (`keep_alive`, ADR-107).
- Claude Code by voice: "open Claude for jarvis" resumes a session in a window, "which Claude sessions do I have", and "tell Claude in jarvis to ..." sends a prompt after a yes. It runs in the background with progress in the chat and a spoken summary, and each edit or command asks you through Jarvis. "So I can watch" sends it in a window instead (ADR-105).
- `docker_run_code`: "run the jarvis code in Docker" runs a project's image and command from `[docker.runners]`, with the folder read-only, no internet by default, limits, and a time limit (ADR-106).
- The chat window is live: `jarvis serve` serves it, and `jarvis ui`, the tray's "Open Jarvis", or saying "open Jarvis" opens it in Brave's app mode. It shows typed and spoken turns, confirmations, questions, Stop, push-to-talk, and the last 20 turns. Only that page may use the socket (ADR-103).
- Open-source readiness: a demo GIF from the chat interface at the top of the README, a quickstart that starts with the offline demo pages, and a CI check that the repository holds no personal data (`scripts/check_personal.py`, ADR-102).

### Changed
- Phone reminders ring first and send their text right after, so the text is on top once you tap KDE Connect's "Found it". With an ntfy topic set, they also go to ntfy as a titled alert (ADR-104).
- The UI demos, tests, and docs use made-up devices and addresses instead of the real ones from live tests.
- `ui-demos/chat.html`: the orb and the edge glow brought together around a conversation. The orb glides from the middle into the header, your words and Jarvis's reply appear live, confirmations are cards in the conversation, and light and dark themes are included (ADR-101).
- `ui-demos/`: six standalone UI concepts (reactor, orb, edge glow, terminal, pill, constellation). Each shows the same seven states, plays a scripted run, and can follow your real microphone. They are offline, one file each, with screenshots in the READMEs (ADR-100).
- Your phone for free: "find my phone" rings it, "send this file / the clipboard / a screenshot to my phone", notifications, and reminders that ring the phone, through KDE Connect on your Wi-Fi or an ntfy push away from home; Claude Code's waiting questions reach the phone too (ADR-098).
- Research on calls where Jarvis speaks: cost, Indian numbers, and the law (RESEARCH.md 2.4); not built (ADR-099).

### Fixed
- A reply that writes a tool's name as text ("open_app notepad") is never read aloud: the model is asked once to make a real call, and otherwise Jarvis says it could not do it (ADR-109).
- An optional argument the model writes as `{"null": true}` now counts as left out (seen with set_reminder's `at`).
- "What's on my screen", "what does this error mean": a local vision model (gemma3:4b) looks at the screen with Windows OCR's exact text; nothing leaves the laptop (ADR-096).
- "What's new in AI": a daily AI and tech digest from news feeds, saved as Markdown with links, and a line in the morning briefing (ADR-097).
- "Play lofi beats on spotify": found with Spotify's search API and started in the app, saying "Playing ..." only when Spotify does (ADR-091).
- "Start the shop project", "run redis on port 6379": compose projects and images started after a yes, then waited for until healthy or answering (ADR-092).
- "Connect to my pi": SSH profiles from config open in Windows Terminal (ADR-093).
- "What changed in my shop repo", "commit it", "push it": the local model drafts the message, and the commit and the push each ask first (ADR-094).

### Fixed
- A time given to a tool that only runs now ("open VS Code at 9" as open_app) is refused instead of running at once (ADR-095).
- "Close Spotify in 20 minutes", "open VS Code at 9": apps opened or closed later, asked once when you say it and checked by the gate again when it runs (ADR-087).
- Opening an app waits for its window and says how long it took.
- Notes: "note that ...", "what did I note yesterday", "open my notes", in a Markdown file per day in Documents (ADR-088).
- "Add groceries and 450 to my budget sheet": a row added to an Excel or CSV file after a yes, through Excel when the workbook is open (ADR-089).
- "Show 18 percent of 2400 in the calculator": the sum typed into Windows Calculator and its answer checked (ADR-090).
- Tests of their own for the router pipeline.
- Jarvis as an MCP server: `jarvis mcp serve` offers the public tools in `[mcp_server] tools` to Claude Code, Claude Desktop, and other clients, through the running Jarvis's policy gate and audit log; a call that needs a yes is asked on Jarvis's own voice and terminal, naming the client (ADR-085).
- `config/ollama/llama3.2-3b.Modelfile`: Llama 3.2 3B as a faster local model option (ADR-086).

### Changed
- The agent loop is a LangGraph graph (route, think, guard, gate, await_confirmation, execute, respond) whose policy gate no path can skip; a tool runs only with a one-time clearance from the gate for exactly its arguments (ADR-083).
- Memories and past commands are found by meaning in ChromaDB, copied once from SQLite, with SQLite as the fallback; vectors are written after the answer (ADR-084).
- "open notepad", "volume 30", and "mute" are answered without the model when the app is in the index (`[router] pipeline`). Every turn records who handled it (`handled_by`).
- The same tool call twice in one turn runs once, and a turn whose calls stay invalid stops with status `limit`.
- The web API client moved to `jarvis/adapters` and tries once more after a timeout or a 502, 503, or 504.

### Added
- Voice replies start speaking at the first sentence while the model is still writing (`[tts] stream`); `first_audio_ms` in each command's timings.
- Memories about you and about the current work, with their own room in the prompt (`[memory] user_chars`, `context_chars`).
- LangGraph and ChromaDB load in the background when `chat` or `serve` starts.

### Documentation
- ARCHITECTURE.md section 4 rewritten around the graph, with a diagram generated from the code (`scripts/architecture_graph.py`).
- Research on Open Interpreter, Leon, OpenVoiceOS, Home Assistant Assist, Willow, Pipecat, LiveKit Agents, Open WebUI, and the strongest JARVIS-style repos, with what Jarvis takes and where it does better (RESEARCH.md section 6). Piper's GPL licence confirmed, so the installer must keep it optional (ADR-006).

### Removed
- The web page, its shader, and the wake overlay, with `jarvis overlay`, the tray's Open Jarvis item, `[overlay]`, `[server] open_browser`, `glfw`, and `moderngl` (ADR-081). A new UI will be built from `ui-demos/`. Old configs and login shortcuts still work.

### Added
- The local API: `GET /health`, the bridge, and the WebSocket, refused to any browser and opened with the token in `bridge.json`.
- "What's 10 + 10" is answered at once without the model: `calculate`, a safe evaluator for sums, percentages, powers, and square roots (ADR-082).
- Past commands, answers, and finished reminders are deleted after 90 days and the audit log after 365 (`[history]`); 0 keeps them forever (ADR-075).
- Focus sessions: reminders wait, timers still ring, and the end says what you missed (ADR-078).
- Clipboard history, off by default and in memory only: "what did I copy earlier", "the second last thing I copied" (ADR-077).
- "Forget what I asked about my doctor", "delete yesterday's commands", "clear my history": `forget_history`, after a yes.

### Changed
- A locked PC says nothing private: speech is cut off, reminders wait until you unlock, and answers stay on the page (ADR-076).
- The microphone closes while the PC is locked: no wake word, push-to-talk, or dictation until you unlock it, and a question waiting for a spoken answer counts as no (ADR-074).

### Fixed
- Jarvis closed by itself on its first spoken answer when voice was off: two copies of `msvcp140.dll` in one process (R58).
- The end of a focus session was never shown in a text chat, and it was spoken over the reminder it had held. It is now printed, and Jarvis's own announcements are spoken one at a time.
- A tool call the model wrote as bare JSON was read aloud instead of run.
- A new confirmation card focused Confirm, so a stray Enter or Space could approve it. It now focuses Cancel.
- After you said no, Jarvis could say "they said no", as if the other person had refused.
- A cancelled tool showed "failed" on the page.

## [1.8.0] - 2026-11-01: New interface and wake overlay (Phase 18)

### Added
- The wake overlay: saying "Hey Jarvis" transforms the whole screen with a reactor and plasma edges, in a window that takes no clicks and no focus and stays out of screen captures. `jarvis overlay demo` shows it; `[overlay]` configures it.
- Live transcripts: your words appear as you speak, on the overlay and the page. `[voice] live_transcript`.

### Changed
- The web page is rebuilt: an icon rail, the reactor as the state indicator, the conversation as a transcript. Dark only. Every feature is kept.

## [1.7.0] - 2026-10-31: WhatsApp calls (Phase 17)

### Added
- `call_contact` calls through the WhatsApp desktop app by default, with a one-time marker proving the right chat opened; `[calls] method = "phone_link"` keeps the `tel:` way.
- `hang_up` ends a WhatsApp call.
- `install.ps1`: one command that checks for uv and Ollama (offering to install them with winget, asking first), installs the Python packages (GPU speech recognition when an NVIDIA GPU is present), downloads the models, creates `config/local.toml` and `.env` from their templates, and downloads the speech models; `-DryRun` only reports. CI runs the dry run.
- This changelog, issue and pull request templates, CODEOWNERS, and Dependabot for GitHub Actions.

### Fixed
- Desktop WhatsApp sends stopped before pressing Send, because the app's web view reports its host pane as focused.

## [1.6.0] - 2026-10-20: Screen reading (Phase 15)

### Added
- Windows OCR (`Windows.Media.Ocr`) for apps that show Windows no text: `read_window_text` falls back to it, `click` can click text found on screen (always asking first, and looking again before the click), and `read_screen` reads every screen.

## [1.5.0] - 2026-10-20: Memory by meaning and the morning briefing (Phase 14)

### Added
- Memories and past commands found by meaning with `nomic-embed-text`, vectors kept in SQLite; up to 500 memories.
- `recall`: "what did I ask about Docker last week", within today, yesterday, a week, a month, a weekday, or a date.
- `briefing`: weather, today's calendar and reminders, unread email and messages (counts and senders only); "good morning" runs it without the model, and the first command of the morning offers it.

## [1.4.0] - 2026-10-20: Faster and smaller (Phase 13)

### Added
- Semantic routing: requests with none of the keywords reach the right tools by meaning (93% of the benchmark right, 86% without).
- Whisper on the GPU with the new `gpu` extra (135 ms a command instead of 1.4 s), falling back to the CPU.
- `scripts/benchmark_stt.py`, including recording your own voice; `jarvis voice --train-wake`, which teaches "Hey Jarvis" your voice with a custom verifier.

### Changed
- Hermes 3 8B stays the default after benchmarking Llama 3.2 3B (87%) and Qwen3 4B Instruct (86%) against it (93%).

## [1.3.0] - 2026-10-20: MCP servers (Phase 12)

### Added
- An MCP client: listed tools from any MCP server become Jarvis tools behind the same policy gate (ask first unless read-only on a trusted server). GitHub's official server in Docker is configured with ten tools; `jarvis mcp list | tools | test`.

## [1.2.0] - 2026-10-20: Mail and calendar (Phase 11)

### Added
- `read_mail`, `read_email`, and `reply_email` (only after a yes, only to the people on the email) over IMAP and SMTP with an app password; `calendar_events` from a calendar's secret iCal link; `jarvis mail test` and `jarvis calendar test`.

## [1.1.0] - 2026-10-20: Dictation and media (Phase 10)

### Added
- Dictation into any app (hold Ctrl+Alt+D): spoken punctuation, typed or pasted with the clipboard restored.
- `media_control` and `now_playing` through Windows media sessions; exact phrases such as "pause the music" run without the model.

## [1.0.0] - 2026-10-20: Hardening, docs, demo (Phase 9)

### Added
- A YAML end-to-end suite run scripted in CI and against the real model, coverage in CI, a troubleshooting guide, a demo script, contributing and security guides.
- The Claude Code bridge: Claude's questions and permission prompts answered by voice or on the page, with optional phone escalation (ntfy or Twilio).
- `search_site`, `call_contact` through Phone Link, Brave as the browser when it is the default, secret redaction in what tools read.

### Fixed
- Voice that failed silently at login (logged, retried, restarted), and database damage from SQLite's WAL-reset bug (rollback journal).

## [0.8.0] - 2026-10-19: Router, memory, tray, startup (Phase 8)

### Added
- Free cloud models (Groq, then OpenRouter) for heavy public questions only, with a privacy guard that refuses private content; memory ("remember that ..."); the tray icon; starting at login.

## [0.7.0] - 2026-10-15: Notifications (Phase 7)

### Added
- Reading the Windows notification center from allowlisted apps (WhatsApp), kept a week, "anything new from Ravi".

## [0.6.0] - 2026-10-15: UI automation, browser, WhatsApp (Phase 6)

### Added
- `type_text`, `click`, `press_keys`, `read_window_text` through UI Automation; Jarvis's own browser through Playwright; contacts; `send_whatsapp`, always after a yes.

## [0.5.0] - 2026-10-15: Web UI (Phase 5)

### Added
- A local web page with chat, a live tool log, confirmation cards, and the microphone, on 127.0.0.1 with a per-launch token.

## [0.4.0] - 2026-10-15: Data APIs and system tools (Phase 4)

### Added
- Stocks, crypto, currency, and weather from free APIs with caching, rate limits, and circuit breakers; volume, brightness, lock, screenshot, clipboard, timers and reminders; `fetch_page`.

## [0.3.0] - 2026-10-15: Apps, VS Code, Docker, files (Phase 3)

### Added
- An index of installed apps, open, focus, and close by name; VS Code and Docker adapters; finding, opening, and reading files inside allowed folders.

## [0.2.0] - 2026-10-15: Voice (Phase 2)

### Added
- Push-to-talk and the "Hey Jarvis" wake word, faster-whisper, Piper or SAPI speech, spoken confirmations, barge-in.

## [0.1.0] - 2026-10-15: Skeleton (Phase 1)

### Added
- The agent loop on Hermes 3 8B through Ollama, the tool registry with risk and sensitivity labels, the policy gate, the audit log, and the CLI.

## [0.0.1] - 2026-10-14: Planning (Phase 0)

### Added
- Architecture, roadmap, setup, decisions, and risks; the repository.

[Unreleased]: https://github.com/PreeyasTumulu/JARVIS/compare/v1.38.0...main
[1.38.0]: https://github.com/PreeyasTumulu/JARVIS/releases/tag/v1.38.0
[1.29.0]: https://github.com/PreeyasTumulu/JARVIS/releases/tag/v1.29.0
[0.3.0]: https://github.com/PreeyasTumulu/JARVIS/releases/tag/v0.3.0
[0.2.0]: https://github.com/PreeyasTumulu/JARVIS/releases/tag/v0.2.0
[0.1.0]: https://github.com/PreeyasTumulu/JARVIS/releases/tag/v0.1.0
[0.0.1]: https://github.com/PreeyasTumulu/JARVIS/releases/tag/v0.0.1
