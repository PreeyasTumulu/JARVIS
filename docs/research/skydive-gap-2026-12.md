# Skydive and Jarvis: what is missing, and in which order to build it

Written on 2026-12-29. It replaces the short comparison in [PLAN.md](../PLAN.md) section 3 as the working list. The phase order at the end is a proposal until you agree to it.

**Where it stands:** steps 0 to 4 of section 8 are built (Phases 45 to 48, version 1.35.0), and your short test of them passed on 2026-12-30 ([TESTLIST.md](../TESTLIST.md)). Of step 4 two gaps stay open: messages in chat apps other than WhatsApp (31), and settings that Windows lets only you change, such as the default browser (24). The tables below describe Jarvis before that.

## 1. The short answer

Skydive's lead comes from three things, and most of the long list below follows from them:

1. **It knows what you are looking at.** "The second one" and "that one" mean something, because it sees the screen all the time. Jarvis reads the screen only when a tool asks for it, and its rules know only which program is in front.
2. **It can press anything.** Jarvis presses controls that have a name. It cannot right-click, double-click, or drag.
3. **You can change your mind while it works.** Jarvis puts a sentence said during a task in a queue and runs it afterwards.

Jarvis is ahead on privacy, on asking before it sends or deletes, on spoken answers, and on cost. Section 6 has those.

## 2. What was checked, and how far to trust it

- **Skydive:** OpenAI's launch page, two help articles, and the system card; twelve articles and reviews; a scorecard of 16 music-studio jobs; five open copies on GitHub. Sources are at the end.
- **Videos:** titles, descriptions, and comments of three hands-on YouTube videos were read. No video was watched, and YouTube did not give a transcript. What other videos show comes from articles that describe them.
- **Not read:** the TechRadar and Inc. reviews did not load, and most of the long Hacker News thread was cut off. No useful Reddit thread turned up.
- **YouTube playback:** no source describes Skydive playing a YouTube video by title or position. It very likely can, because it sees the page and clicks. That is a conclusion, not a report.
- **Jarvis:** the code on `phase/44-your-apps`, plus 74 commands in Skydive's style put through the real router with this laptop's list of apps. Nothing was carried out. The language model was not started (Ollama was off and memory was short), so for commands that reach the model this shows which tools it would be offered, not which one it would pick.

## 3. Your example, traced

| You say | What happened before Phase 45 | Why |
|---|---|---|
| "Open YouTube" | Chrome opens | Chrome puts YouTube, Gmail, Drive, Docs, Sheets, and Slides in the Start menu as apps. Jarvis takes an installed app before a website, so it starts Chrome's app. Your default browser is Brave and is never asked |
| "Open YouTube in Brave" | right: a tab in Brave | the browser is named, so the website rule runs. **Use this until it is fixed** |
| "Play the first video" | the model gets Spotify, volume, and play or pause to choose from | no tool can pick something on a page |
| "Click the first video" | looks for a control called "first video" | controls are found by name only; "first" means nothing |
| "Play the video about ..." | the same as "play the first video" | the same |
| "Play lofi beats on YouTube" | at best the results page | `search_site` opens results and stops there |
| "Search for ..." with YouTube in front | a general web search | the page in front is not considered |
| "Skip ahead 30 seconds", "full screen", "captions" | no tool for it | `media_control` has play, pause, next, and previous |

"The first video" also needs a definition. On a real results page for "lofi beats" the first items were a channel card, a mix, and two adverts. The first ordinary video came after them.

## 4. Everything Skydive does, next to Jarvis

**Has:** works in Jarvis today, though some of it still waits for your own test. **Part:** works in some cases. **Missing:** no way to do it.

### Listening and understanding

| # | Skydive | Jarvis | State |
|---|---|---|---|
| 1 | Switched on once, no name needed | the same since Phase 43 | Has |
| 2 | Voice and typing in one session | voice, chat window, terminal | Has |
| 3 | Asks a short question when unsure | `ask_user` | Has |
| 4 | Tells commands from rambling, noise, and restarted sentences | judges by the words; cannot tell voices apart | Part |
| 5 | Standing instructions ("use this app for email") | memories reach the model, but the rules that answer first do not read them | Part |
| 6 | Understands "that one", "this", "here" | nothing connects these words to the screen | Missing |
| 7 | Follow-ups: "the second one", "again", "more" | sent to the model with a general set of tools | Missing |
| 8 | Changes course mid-task: "no, the other file" | waits in a queue until the task ends | Missing |
| 9 | Starts before you finish speaking | starts about half a second after your last word | Missing |
| 10 | Fills in steps you did not say (looked up the official form to check an email against it) | does what was said | Missing |
| 11 | Mixed languages (English and Kannada in one demo) | speech is English only | Missing |

### Browser and media

| # | Skydive | Jarvis | State |
|---|---|---|---|
| 12 | Opens a site where you want it | wrong for sites that Chrome installed as apps | Part |
| 13 | Reads or sums up the page in front | can read a window, but "what is this video about" is offered file tools | Part |
| 14 | Fills in a form and stops before submitting | in Jarvis's own browser window, not in your Brave tabs | Part |
| 15 | Controls playback | play, pause, next, previous; no seeking, speed, captions, or full screen | Part |
| 16 | Picks an item on a page by place or by part of its title | none | Missing |
| 17 | Plays a video you describe | none | Missing |
| 18 | Goes to a tab by name, lists tabs, closes the others | next, previous, new, close, reopen | Missing |
| 19 | Uses the search box of the site in front | none | Missing |
| 20 | Compares and shops across sites, fills a cart | none | Missing |
| 21 | Collects things from pages into a sheet or document | none | Missing |

### Working in apps

| # | Skydive | Jarvis | State |
|---|---|---|---|
| 22 | Clicks anything it can see | controls with a name; text found by reading pixels, after a yes | Part |
| 23 | Several steps in one app | `operate_app`; proven only for short tasks in Notepad | Part |
| 24 | Finds and changes a setting | dark mode, brightness, volume, power, and Settings pages; not "make this my default browser" | Part |
| 25 | Types, edits, and formats text | types, rewrites the selection; formatting only through menus | Part |
| 26 | One task across several apps | one app per task | Missing |
| 27 | Right-click, double-click, drag | left click and scrolling only | Missing |
| 28 | Notices what its action changed | reports "done" when the steps ran | Missing |
| 29 | Works where controls have no names (video editors, drawing, music software) | none | Missing |
| 30 | Slower or faster clicking and typing, as you like | fixed | Missing |

### Everyday work

| # | Skydive | Jarvis | State |
|---|---|---|---|
| 31 | Messages people in any chat app | WhatsApp only | Part |
| 32 | Writes a new email | replies only | Missing |
| 33 | Adds or moves a calendar event | reads the calendar only | Missing |
| 34 | Moves, renames, and groups files, makes folders | finds, opens, and reads files | Missing |
| 35 | Charts, pivots, comparing and highlighting in sheets | adds a row | Missing |
| 36 | Writes in Google Docs, changes slides | none | Missing |

### Showing you how

| # | Skydive | Jarvis | State |
|---|---|---|---|
| 37 | Points at a control and explains it | the orb goes to what Jarvis presses, not to what you ask about | Part |
| 38 | Draws circles, arrows, and notes on the screen | none | Missing |
| 39 | Walks you through something step by step | none | Missing |

### Control and safety

| # | Skydive | Jarvis | State |
|---|---|---|---|
| 40 | Moving the mouse takes over | the same, and any key | Has |
| 41 | Stop button, shortcut | "stop", a hotkey, the notch | Has |
| 42 | Pauses a few seconds before sending or deleting | waits for your yes, without a time after which it goes ahead | Has |
| 43 | A safety check can block an action | the policy gate, in code, with a log | Has |
| 44 | Continues a paused task where it was | a stopped task is over | Missing |

## 5. How people really use it

| Works well | Goes wrong |
|---|---|
| dictating an email and correcting it by voice | published an article nobody had checked |
| filling a sheet from pages or spoken numbers | moved 3 of 5 files |
| charts and filters in analytics tools | stuck for three minutes on selecting a logo |
| a legal form in about 5 minutes, stopping before "submit" | cut the wrong track in a video editor |
| comparing prices, filling a cart | slows down and gets confused when you talk to it mid-task |
| finding a moment in a long video | opened private windows during a live stream |
| hands-free editing for people who cannot use a mouse | in 16 music-studio jobs: 6 done alone, 8 with help, 2 failed |

What users complain about most: it is not clear when a task is finished, it answers only in small text bubbles, and listening uses up the paid hours even in silence.

**What this means for Jarvis:** in the one scorecard there is, Skydive needed a person's help in half of the jobs. Being easy to correct, and honest about what happened, is worth more than being clever. Both can be built on this laptop.

## 6. Where Jarvis is ahead

- The screen never leaves your PC. Skydive streams every visible window to OpenAI and cannot leave one out.
- Sending, deleting, and buying wait for your yes, and a log shows what ran.
- It answers aloud, and runs without a paid plan or an hourly limit. Skydive starts at 100 dollars a month for about 5 hours a week.
- It has reminders, WhatsApp, notifications, your phone, Docker, git, Claude Code, meeting notes, and a briefing.

**Not worth copying:** fast games, and streaming the whole screen to a cloud model. The first needs a data centre, the second gives up the reason Jarvis exists.

## 7. How to build what is missing

### Reaching your own Brave

| Way | Good for | Catch | Verdict |
|---|---|---|---|
| Look up the video first, then open its address | "play X on YouTube" in one step | reads YouTube's page format, which can change; YouTube's official interface with a free key is the backup | **use it.** Tried today: 1.0 s from words to five playable videos, without adverts |
| Windows' list of controls on the page | "the first video", "the one about ...", tabs by name | needs rules for adverts and mixes; it is one suspect for the crash of 2026-12-28 | **use it**, after the crash is fixed |
| YouTube's own keys (L, J, F, C, M) | seeking, full screen, captions | only while the page has the keyboard | **use it** |
| A small Jarvis extension in Brave | exact tab lists, seeking to a time, any page | you install it by hand; one more thing to keep safe | later, if the first three are not enough |
| Chrome's remote debugging | everything | gives full access to the browser and asks at every connection; nothing found says that Brave supports it | no |

### Understanding what you mean

Hermes 3 8B will not become GPT-6.1. What helps is giving it less to guess:

1. **A short note of the moment**, kept in code: the window and site in front, the last list shown or read out, the last thing done. "The second one", "again", and "that" are looked up there before any model is asked.
2. **Rules by place.** With YouTube in front, "play", "search", and "next" are about YouTube. With Spotify in front, about Spotify.
3. **Close names count.** "The video about decorators" is compared with the titles on the page; two close matches lead to one question.
4. **Corrections change the task.** "No, ..." and "not that" during a task stop the current step and give the new words to the same task.
5. **A test list.** The 74 commands of today, grown to about 150 with your own words, with the right answer for each. Every phase has to raise the score.

Open copies of Skydive do parts of 1 and 2 as well: OpenSky and Freefall answer everyday commands without a model and keep "again" and "more" alive for 15 seconds, and localdive asks when its model is not sure enough.

## 8. Proposed order

S is a day or two of building, M under a week, L more.

| Step | What | Closes | Size | Done when |
|---|---|---|---|---|
| 0 | **The open faults of Phase 44:** the crash of 2026-12-28 and the failing Windows check on GitHub | | S to M | a day of use without a crash; the check is green |
| 1 | **Your browser, properly:** sites open in your default browser, "play X on YouTube", the first, second, or named video, playback keys, tabs by name, the search box of the site in front | 12, 15 to 19 | M | "open YouTube", "search for lofi", "play the second one", "full screen", "go to the Gmail tab": all in Brave, ten times in a row |
| 2 | **What you mean:** the note of the moment, follow-ups, corrections mid-task, standing instructions, the test list | 5 to 8, 13, 44 | M | 90 percent of the test list, and it asks instead of guessing on the rest |
| 3 | **It sees what it did** (Phase 47 in the plan) and all mouse actions | 22, 23, 25, 27, 28, 30 | L | 20 of 30 tasks finish without help; "done" is never said when nothing changed |
| 4 | **Everyday work:** new emails, calendar events, moving and renaming files, more in sheets | 24, 31 to 35 | L | each works by voice, with a yes before anything is sent or moved |
| 5 | **Across apps, and starting early** (Phase 53) | 9, 10, 14, 20, 21, 26, 36 | L | "put the prices of these three into my sheet" works |
| 6 | **Show me how:** point, circle, step by step | 37 to 39 | M | "where do I turn on captions" circles the button |
| 7 | **Your voice, your languages** (Phase 52), and a small vision model for apps without names | 4, 11, 29 | L | another person's "open Notepad" does nothing; one Hindi or Telugu command works |

Step 1 comes before the bigger ones because it is what you meet every day, it is mostly rules and not models, and the note of the moment in step 2 needs the page reading it adds.

## 9. Sources

**OpenAI:** [Meet Skydive](https://openai.com/index/meet-skydive/), [using it on Mac and Windows](https://help.openai.com/articles/20001745), [holiday offer](https://help.openai.com/articles/20001753), [system card](https://deploymentsafety.openai.com/gpt-6-1-terra/skydive) (partly read as a summary).

**Hands-on:** [MacStories](https://www.macstories.net/stories/openais-skydive-redefines-computer-use-again/), [Analythical](https://analythical.com/blog/chatgpt-skydive-review), [Helen Fan, legal work](https://helenfan1.substack.com/p/what-is-openais-skydive-and-what), [MindStudio](https://www.mindstudio.ai/blog/skydive-hands-on-first-impressions), [BCHILL MIX, 16 studio jobs](https://bchillmix.com/blogs/news/openai-skydive-music-recording) (scored from videos; the site sells mixing services).

**Overviews:** [Damex, about 30 demos](https://damex.digital/blog/openai-skydive-review/) (an agency; its counts could not be checked), [TechCrunch](https://techcrunch.com/2026/12/14/openais-skydive-offers-high-speed-voice-controlled-computer-use/), [9to5Mac](https://9to5mac.com/2026/12/21/openais-skydive-gives-great-demo-on-iphone-and-mac-as-steve-might-have-said/), [Zapier](https://zapier.com/blog/openai-skydive/), [Simular](https://www.simular.ai/articles/what-is-openai-skydive), [dev.to](https://dev.to/kislay/skydive-is-openais-boldest-bet-yet-how-it-works-what-it-costs-where-it-breaks-4b97), [Paragon](https://paragonaimag.substack.com/p/skydive-explained-chatgpt-drives), [24 use cases](https://hiteshmotwani.com/chatgpt-skydive-guide/) (suggestions, not tests).

**Videos (descriptions and comments only):** [four real jobs](https://www.youtube.com/watch?v=foXNiJt5I9U), [real workflows](https://www.youtube.com/watch?v=5P7mlyPIlNQ), [48 hours later](https://www.youtube.com/watch?v=XPbq-GL4-MY).

**Open copies:** [OpenSky](https://github.com/Abhishek764/opensky), [Freefall](https://github.com/walidboulanouar/freefall), [localdive](https://github.com/EschatiaLabs/localdive), [Mikuda](https://github.com/ferdousmikdad/Mikuda), [open-skydive](https://github.com/zouravv/open-skydive).

**Controlling a running browser:** [Chrome DevTools for agents](https://developer.chrome.com/docs/devtools/agents/get-started/configuration).
