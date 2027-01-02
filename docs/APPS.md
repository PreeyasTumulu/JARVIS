# Teach Jarvis an app

What Jarvis can do inside Word, YouTube, or VS Code stands in one small file per app, in [`config/apps`](../config/apps). You need no code to change one or to write a new one (ADR-202).

## What is there

| App | Commands | For example |
|---|---|---|
| Word, Google Docs | 35, 31 | "make this bold", "heading two", "find budget in this document", "add a comment", "go to page 7" |
| Excel, Google Sheets | 23, 14 | "sum this column", "filter this", "make this a percentage", "next sheet" |
| PowerPoint, Google Slides | 19, 14 | "new slide", "start the slideshow", "go to slide 7", "black screen" |
| YouTube | 15 | "like this video", "subscribe", "skip the ad", "show the comments" |
| Gmail | 19 | "open my drafts", "show me unread emails from Ravi", "archive this" |
| Google Maps | 20 | "directions from home to the airport", "cafes near me", "show the traffic" |
| Google Meet, Zoom, Teams | 12, 16, 13 | "mute me", "turn my camera off", "raise my hand", "share my screen" |
| VS Code (also Cursor, Windsurf, Antigravity) | 39 | "go to line 40", "comment this out", "search the project for login", "run this file" (asks) |
| Spotify | 12 | "shuffle", "open my liked songs", "like this song" |
| File Explorer | 16 | "go up a folder", "new folder", "rename this", "delete this" (asks) |

A command works when its app is in front of you, or when you name it ("bold this in Word"). A few work from everywhere while the app is open behind other windows, such as "mute me" in a call.

WhatsApp and the Claude app are not in the list, because they have tools of their own that do more.

## Write your own

Put a file into the folder `apps` in your data folder (`%LOCALAPPDATA%\Jarvis\apps`), for example `notion.toml`, and start Jarvis again:

```toml
name = "Notion"
programs = ["notion"]          # the name of its .exe, without ".exe"
pages = ["Notion"]             # for a site: what stands in the title of its pages

[commands.new_page]
say = ["[make|create] [a] new page"]
keys = "ctrl+n"
said = "A new page."

[commands.search]
say = ["(search|find) [notion] [for] {words}"]
keys = "ctrl+p"
type = "{words}"
then = "enter"
```

**How people say it:** `[...]` may be left out, `(a|b)` is one of these, `{n}` is a number, also in words, and `{words}` is whatever you say there. Words of politeness around it ("could you ... please") are taken away before.

**What it does,** in this order:

| Key | Meaning |
|---|---|
| `open` | an address that begins with `https://`, `spotify:`, or `ms-settings:`; `{words}` is put into it |
| `press` | a button, by how its name begins. Several names: the first that is there |
| `keys` | a key or keys. With `press`, only when there is no such button |
| `type`, `then` | text for the box that the keys opened, and the key after it |
| `said` | what Jarvis answers |
| `there`, `already` | a button that is only there when it is so already, and what to say then |
| `asks` | `true`: Jarvis asks first |
| `anywhere` | `true`: also when the app is neither named nor in front |
| `unless` | words that must not be in `{words}` |
| `quiet` | `true`: nothing changes in the window, so Jarvis does not look for it |
| `within` | `true`: also works in the box of `not_in` (below) |

Some apps have a box that keeps most keys for itself, such as the terminal in VS Code. Above the commands, `not_in = "Terminal"` names that box and `leave = "ctrl+1"` is the way out of it, which Jarvis presses first.

A file with the name of one of Jarvis's own takes its place. A file with a mistake is left out, and the log says which line.

## What keeps it safe

- A file can only press keys, press buttons, type, and open addresses of the three kinds above. It cannot start a program.
- Nothing is typed when the box did not open, and never into a password field.
- **Your own files ask** by the same rules as any other click and key press. Jarvis's own do not, because somebody looked at each of their commands. What deletes, records, or runs a program asks in both.
- Everything passes the policy gate and stands in the audit log like any other tool.

## Buttons and keys change

Apps rename buttons and move keys. Jarvis looks at the window afterwards and says so when nothing happened. File Explorer, VS Code, Google Maps, and YouTube's buttons are tried on GitHub at every change of these files (`scripts/apps_check.py`); the others need an account or a licence and were only checked against the makers' own lists of keys (RISKS R122).

## Teach a model with them

The same files say what a sentence means, so they can teach a small model. This writes about 5,000 examples in the form that training tools read:

```powershell
uv run python scripts/app_examples.py --out examples.jsonl
```

They come only from the files, never from anything you said. What to do with them, and whether it is worth it, is in [research/ten-apps-2027-01.md](research/ten-apps-2027-01.md).
