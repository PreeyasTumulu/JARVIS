# The short test: Phases 44 to 51

**Run on 2026-12-30 by the user, with their own voice, apps, and accounts: all 26 fine.** The words "never tried" below are from before that.

Phase 52 has its own nine steps, Phase 53 its own ten, Phase 54 its own nine, Phase 55 its own six, Phase 56 its own eight, Phase 57 its own six, Phase 58 its own seven, and Phase 59 its own seven: [ROADMAP.md](ROADMAP.md).

One list instead of eight, about 15 minutes. It has only what a machine cannot check: your voice, your own apps and accounts, and whether you like what you see. The full lists stay in [ROADMAP.md](ROADMAP.md).

## Before you start

1. **Have this list somewhere else than in the Claude app,** for example on your phone. Part 4 moves Claude away from what it shows.
2. Quit Jarvis in the tray menu, and start Ollama.
3. In the project folder:

   ```powershell
   git pull
   ```

4. Make a contact that is really you, so that every test message goes to yourself. Put in your own number and address first. As it stands here, Jarvis refuses it:

   ```powershell
   uv run jarvis contacts add "Robin" "+91 YOUR NUMBER" --email "YOUR ADDRESS"
   ```

5. Open Brave and be signed in to Gmail. Open WhatsApp. Open Notepad with a **new, empty tab**, because Jarvis types into the one it sees.

Begin every sentence with "Hey Jarvis", or hold `Ctrl+Alt+J` while you speak. When it asks and the list says nothing else, say yes.

**When something goes wrong,** write down the number and what happened, and go on. Do not repeat it more than twice.

## 1. The look (1 minute)

| # | Do | Right when |
|---|---|---|
| 1 | `uv run jarvis notch demo`, and watch the top of the screen. At **Hold to delete**, hold the red button. It deletes nothing | it is quick, readable, and nothing disturbs you. The button fills up only while you hold it |

Now start Jarvis: `uv run jarvis serve --tray --wake`

## 2. Your browser (3 minutes)

| # | Say | Right when |
|---|---|---|
| 2 | "Open YouTube" | a tab in Brave, not Chrome |
| 3 | "Search for lofi beats" | the results are in the same tab |
| 4 | "Play the second video" | it is the second one from the top |
| 5 | "Skip ahead 30 seconds", "full screen", "exit full screen" | the player does each one |
| 6 | "Turn the volume up", "a bit more", "undo that" | up, up a little, and one step back |
| 7 | "Open Gmail", then "go to the YouTube tab" | it goes back to the tab that was open, and opens no new one |
| 8 | "Close the YouTube tab" | it asks first, and closes only that tab |

## 3. Windows (3 minutes)

| # | Say | Right when |
|---|---|---|
| 9 | "Type hello from Jarvis in Notepad" | every word is there |
| 10 | "Open Calculator", then "in Calculator, press seven, then plus, then five, then equals" | it shows 12. The orb goes to the buttons, and you can follow the steps |
| 11 | "Open display settings", then "turn on night light in Settings", twice. Then "turn off night light in Settings" | the second time it says that it is already on |
| 12 | "Set a tea timer for one minute" | a drop with its name beside the notch, and it rings |
| 13 | "Start study mode", then press **Undo** in the notch with the mouse | the volume goes to 20 and comes back |

## 4. Claude (4 minutes)

| # | Say | Right when |
|---|---|---|
| 14 | "Open Claude", then "go to chat mode" | it is in chat mode |
| 15 | "Open the second chat", then "open the second pinned chat" | both are the ones you meant |
| 16 | "Switch to new tab" | a new, empty chat |
| 17 | "Type", then a sentence, then "stop typing" | Claude's own microphone comes on. The sentence stays in the box, "stop typing" does not. **Never tried before** |
| 18 | "Type", then a harmless question, then "send it" | the question is sent |
| 19 | "Go to code mode", and open a session. "Close the activity panel", then "open the activity panel" | it closes and opens |
| 20 | "Open projects", then "open your library" | both pages open. If Claude puts a dialog in front: "close the dialog" |
| 21 | "How much usage is left?", in Claude and again in Brave | both limits, the same as in Claude's own window. The second time Brave is in front again afterwards |

## 5. Messages, mail, and calendar (4 minutes)

| # | Say | Right when |
|---|---|---|
| 22 | "What's new on WhatsApp?" | it says who wrote, and opens no chat |
| 23 | "Message Robin saying this is a test", and say **no** | it reads out the name and the words, and nothing is sent |
| 24 | The same again, and say **yes** | it arrives in your own chat, once |
| 25 | "Email Robin that this is a test". Listen to the address before you say yes | it is sent, and it is in your inbox. **Never tried with a real account** |
| 26 | "Schedule a test meeting tomorrow at 4", and yes | it is in your Google Calendar, at the right time. Delete it yourself afterwards. **Never tried with a real account** |

## Afterwards

Tell Claude the numbers that went wrong, for example "11 and 17 failed", and what you saw. "All fine" is enough when nothing did. The contact goes away with `uv run jarvis contacts remove "Robin"`.

**Not on this list,** because it passed in real windows without you: moving and renaming files, Excel, Paint, clicking and scrolling in other apps, and drag and drop. Remote Control in Claude is not on it either: you tried it twice on 2026-12-30, and only "turnoff" had to be fixed.
