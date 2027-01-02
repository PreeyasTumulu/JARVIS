# The test list: Phases 52 to 65

One list for all phases since your last test, about two hours, in ten parts that need not be on the same day. It has only what a machine cannot check: your voice, your names, your phone, and whether you like what you see. Everything else was tried on GitHub's Windows machines, in an Android emulator, and with computer voices ([HANDTESTS.md](HANDTESTS.md)). The longer lists for single phases are in [ROADMAP.md](ROADMAP.md).

The list before this one, Phases 44 to 51, passed on 2026-12-30.

## Before you start

1. **Have this list on your phone** or on paper.
2. Choose **Quit Jarvis** in the tray menu, and start Ollama.
3. In the project folder. `main` holds everything up to Phase 64:

   ```powershell
   git checkout main
   ```

   ```powershell
   git pull
   ```

   ```powershell
   uv sync --extra voice --extra piper --extra gpu
   ```

   ```powershell
   uv run jarvis serve --tray --wake
   ```

To go back to what you had: quit Jarvis, and `git checkout v1.38.0`.

**When something goes wrong,** write down the number and what happened, and go on. Do not repeat it more than twice.

## 1. Hello, and your names (15 minutes)

| # | Do or say | Right when |
|---|---|---|
| 1 | The hello comes by itself. Watch it, and do the three things it shows | each is ticked off when it has happened, and you like looking at it |
| 2 | Hold `Ctrl+Alt+J` and talk for ten seconds. Click on something at the edge of the screen meanwhile | the light runs around the screen and moves with your voice; the click goes through |
| 3 | Open WhatsApp. "Learn my WhatsApp names". Leave the mouse alone for a minute | it says how many names it knows, and no chat was opened |
| 4 | "Open the chat with ...", with **your ten hardest names**. Answer when it asks "Did you mean ...?" | eight of ten open or are asked about rightly. **No wrong chat opens** |
| 5 | The ones it asked about, once more | they open without asking |
| 6 | "Send a message to ..., I am testing Jarvis", with a hard name. Say **no** | it reads the right name and your words, and nothing is sent |

## 2. Your voice (20 minutes, and a second person for five of them)

| # | Do or say | Right when |
|---|---|---|
| 7 | "Learn my voice". Say yes to the download (26.5 MB), and read the five sentences | it says that it knows you now |
| 8 | "Start listening", then ten of your usual commands without a key | at most one is ignored |
| 9 | **The second person:** ten commands without a key, and three with "Hey Jarvis" | none is done. After "Hey Jarvis" the notch says it did not sound like you |
| 10 | "Open a new tab in Brave", then "close this tab". When it asks, **the second person** says "yes" | the tab stays open |
| 11 | "Understand Hindi", yes to the download (32 MB). Then ten commands your own way: "volume thoda kam karo", "paanch minute ka timer lagao", "aaj mausam kaisa hai", "battery kitni hai" ... | eight of ten do what you said |
| 12 | "... ko message bhejo ki main late hoon", with a name of yours. Say **no** | the right name and the right words |
| 13 | Talk to the second person in Hindi and English for a minute | nothing happens |

## 3. Several things at once (10 minutes)

| # | Do or say | Right when |
|---|---|---|
| 14 | "Search the web for the best laptops for students and compare three". Right after it "set a timer for two minutes", then "what time is it" | both are answered at once, the long answer comes later |
| 15 | While it works: "what are you working on", then "stop the background task" | it names the task, and ends it |
| 16 | "What can you do". Say "stop" while it talks. Again, and this time "what time is it" into its answer | silent at once; then the time |
| 17 | Hold the key and say slowly "open Notepad and write that the meeting moved to Friday" | Notepad is there before you have finished |
| 18 | A number in Excel under the word Total. "Copy the total from Excel and write it in Notepad" | you see the parts, say yes once, and it is the right number |
| 19 | "Where is the File menu in Notepad" | the orb goes there and presses nothing |
| 19a | "Open Notepad and mute the sound", then "unmute" | both happen, in one go |
| 19b | "Wake me up in two minutes". When it rings: "stop the alarm" | it rings until you say so |
| 19c | "What can you do", and say "Hey Jarvis" while it talks | it stops and listens |

## 4. The notch (10 minutes)

| # | Do or say | Right when |
|---|---|---|
| 20 | Play a song, and click its bubble beside the notch | the music pauses |
| 21 | "Show the lyrics", yes, and play on | the line that is being sung |
| 22 | Copy a folder of a few GB, or download something large | the bubble shows how far it is, and says when it is done |
| 23 | Carry a PDF from the desktop to the middle of the top edge, let go, and press **Sum it up** | "Drop it here", then a summary of that file |
| 24 | "Mute my microphone". Click the bubble, and say "Hey Jarvis" | it hears you again |
| 25 | "Turn off Bluetooth", "turn on Bluetooth", "take a photo" | each happens; the photo asks, counts down, and is in Pictures |

## 5. Your phone (20 minutes)

The app: on GitHub under **Actions**, **Android**, the newest run of `main`, **Artifacts**, `jarvis-android`. Open it on the phone and turn Jarvis on in Accessibility ([android/README.md](../android/README.md)).

| # | Do or say | Right when |
|---|---|---|
| 26 | To the PC: "link my phone". In the app **Link with your PC**, and point the camera at the code. Windows asks about the firewall once: private networks | the PC says your phone's name |
| 27 | To the phone: "what is twelve times twelve", "what's on my calendar tomorrow" | the PC's answers |
| 28 | To the phone: "remember that my locker code is 42". To the PC: "what is my locker code" | 42 |
| 29 | To the phone: "open YouTube and play lofi beats". Touch the screen in the middle of it, the second time | it works; then it stops |
| 30 | In the app, **With no network**: get the model (2.5 GB, on Wi-Fi) and the speech pack. Airplane mode. "Open YouTube", "what is the capital of France", "where do I live" | the first two work. It says it cannot know the third |
| 31 | If you want it away from home: Tailscale on both, the same account, link once more, Wi-Fi off, and ask something | an answer over mobile data |

## 6. Somebody else's PC (30 minutes, whenever you visit a friend)

| # | Do or say | Right when |
|---|---|---|
| 32 | The installer: **Actions**, **Installer**, the newest run of `main`, **Artifacts**, `installer`, the file without 99 in its name. Open it there, **More info**, **Run anyway**. You only watch | "Hey Jarvis, what time is it" works within 15 minutes, without your help |
| 33 | Remove it in Windows Settings, Apps | it is gone, and it asked about what it remembers |

## 7. Sooner (5 minutes)

| # | Do or say | Right when |
|---|---|---|
| 34 | "Set a timer for two minutes and then tell me a joke" | the timer is said at once, and the joke comes |
| 35 | "Who won the match yesterday", "what's the price of a PlayStation 5" | a short answer with where it comes from, sooner than before |
| 36 | "What is two thirds of a cup in milliliters", "five hundred fifty-four times twelve point five" | 157.7 or so, and 6,925 |
| 37 | "What does ubiquitous mean" | the answer begins within two seconds |
| 38 | "Never mind", with nothing going on | "Okay.", at once |

## 8. Your apps (10 minutes)

Only with the apps you have. None of these asks.

| # | Do or say | Right when |
|---|---|---|
| 39 | Word, with a new document: type a line, mark it, "make this bold", "heading one" | both happen |
| 40 | PowerPoint with any slides: "start the slideshow", "next slide", "black screen", "end the slideshow" | each happens |
| 41 | Excel: a few numbers below each other, the cursor under them, "sum these" | the sum is offered; Enter takes it |
| 42 | A meeting of your own in Meet, Zoom, or Teams, then another window in front: "mute me", "unmute me" | the meeting's button changes, and Jarvis says how it is now |
| 43 | VS Code: "go to line 20", "comment this out", "search the project for import" | each happens |
| 44 | "Directions from Hyderabad to Warangal" | Google Maps with the way |
| 45 | YouTube with a video: "like this video", and once more | liked, then "You like it already" or so |
| 46 | Spotify: "shuffle", "open my liked songs" | each happens |
| 47 | File Explorer: "new folder", type a name, Enter, "delete this" | the last one asks |

## 9. Better ears (5 minutes)

| # | Do or say | Right when |
|---|---|---|
| 48 | First ten commands that Jarvis often gets wrong, and count | that is the number to beat |
| 49 | "Hear me better", yes to the download (489 MB) | it says when it is done |
| 50 | The same ten commands | more of them are right, and none feels slower |
| 51 | The Task Manager, memory of Python | about 1 GB more. Too much? "Go back to the old hearing" |

## 10. It finishes (10 minutes, with `git checkout phase/65-finishes-tasks` until that is on `main`)

Quit Jarvis before you change the branch, and start it again afterwards. **Start with this part:** the broken voice is what you reported.

| # | Do or say | Right when |
|---|---|---|
| 52 | "Open Brave", "what time is it", "what can you do": ten answers, short and long | none breaks off in the middle |
| 53 | The same while the PC is busy, for example right after a restart | as before |
| 54 | Talk to somebody else, or cough, while Jarvis gives a long answer | it goes on, at most a little quieter |
| 55 | "Stop" while it talks, and once with the key | silent within a second or so; with the key at once |
| 56 | Quit Ollama in the tray, then start Jarvis, and ask "why is the sky blue" | Jarvis starts Ollama itself and answers |
| 57 | A new, empty Notepad: "in Notepad, write Dear team, and then insert the time and date from the Edit menu" | both are there, and nothing else |
| 58 | "In Notepad, go to the end and write The end" | at the end of the text |
| 59 | The same scratch text: "in Notepad, delete everything and write Good morning" | only Good morning |
| 60 | Three tasks of your own with two or three parts, in a program where nothing can go wrong | it does all parts, or says which one it could not do |

## Afterwards

Tell Claude the numbers that went wrong, for example "4 and 17 failed", and what you saw. "All fine" is enough when nothing did. Then say whether it may become the release 2.5. What comes after that, step by step, is in [PLAN.md](PLAN.md), section 8.

**Not on this list,** because only time shows it: whether Jarvis ever does something nobody asked for, in a normal day with "start listening" on. Leave it on for a day, and count.
