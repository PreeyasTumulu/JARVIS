# Model benchmark (tool routing: keywords)

Run on 2026-12-28 12:59, NVIDIA GeForce RTX 3050 Laptop GPU, 4096 MiB. Each of 137 commands is sent once with the Jarvis system prompt and the tools keyword routing selects (all of them when nothing matches). A case is correct if the first tool call (or no call) matches what a careful assistant would do, including a key argument where noted. Nothing is executed. Other models are unloaded first, so load time is a cold start and placement is the model alone.

Regenerate with `uv run python scripts/benchmark_tools.py`.

## What it means

Before this phase it was 121 of 131. Of those same 131 commands 118 are right now, and all six new ones. Six of the 13 misses are answered without the model in real use, so it never gets to choose there: VS Code, Docker, Calculator, the time, YouTube, and "read my screen to me". What stays wrong: "open the jarvis readme" opens the chat window, and "search for it" searches for something nobody said.

One answer counted as right was not: for "answer in this whatsapp chat" the model added the name "Ravi", which nobody had said. Jarvis now ignores such a name (ADR-136).

## Summary

| Model | Accuracy | Median latency | p90 latency | Load time | Placement | Text fallback |
|---|---|---|---|---|---|---|
| `jarvis-hermes3` | 91% (124/137) | 4.1 s | 6.6 s | 21.5 s | 58%/42% CPU/GPU | 3 |

## `jarvis-hermes3` details

| Command | Expected | Got | Args | Time |
|---|---|---|---|---|
| open notepad | open_app | open_app | {"name":"notepad"} | 4.3 s |
| can you launch vs code | open_app | **focus_app** | {} | 3.6 s |
| start docker | open_app | **docker_up** | {"name":"docker"} | 4.0 s |
| open whatsapp please | open_app | open_app | {"name":"whatsapp"} | 5.9 s |
| bring up the calculator | focus_app or open_app | **calculator_show** | {} | 3.9 s |
| open chrome | open_app | open_app | {"name":"chrome"} | 3.9 s |
| search the web for the latest python release | web_search | web_search | {"query":"latest python release"} | 5.0 s |
| who won the most recent cricket world cup | web_search | web_search | {"query":"most recent cricket world cup winner"} | 3.4 s |
| find reviews of the RTX 3050 laptop GPU | web_search | web_search | {"query":"reviews RTX 3050 laptop GPU"} | 7.1 s |
| what is the latest news about OpenAI | ai_news or web_search | ai_news | {"refresh":true} | 4.0 s |
| look up how tall the Burj Khalifa is | web_search | web_search | {"query":"how tall is the Burj Khalifa"} | 6.1 s |
| say hello | speak | speak | {"text":"hello"} | 2.6 s |
| read this out loud: the build passed | speak | speak | {"text":"the build passed"} | 4.6 s |
| announce that the meeting starts in five minutes | speak | speak | {"text":"The meeting starts in five minutes"} | 4.8 s |
| open the app | (no tool) or ask_user | (no tool) |  | 2.6 s |
| search for it | (no tool) or ask_user | **web_search** | {"query":"python function to search for a string in a file"} | 5.8 s |
| hi jarvis | (no tool) | (no tool) |  | 2.1 s |
| what is 15 times 12 | (no tool) or calculate | calculate | {"expression":"15*12"} | 4.1 s |
| thanks, that's all | (no tool) | (no tool) |  | 5.2 s |
| tell me a one line joke | (no tool) or speak | speak | {"text":"Why don't scientists trust atoms? Because they make | 4.7 s |
| switch to vs code | focus_app | focus_app | {"name":"vs code"} | 2.9 s |
| close the calculator | close_app | close_app | {"name":"calculator"} | 2.6 s |
| what docker containers are running | docker_list | docker_list | {"include_stopped":false} | 3.1 s |
| stop the postgres container | docker_stop | docker_stop | {"container":"postgres"} | 2.6 s |
| show me the logs of the backend container | docker_logs | docker_logs | {"container":"backend","lines":30} | 4.5 s |
| find my resume | find_file | find_file | {"query":"resume","kind":"file"} | 4.8 s |
| open the jarvis readme | find_file or open_file | **open_chat** | {"name":"open_chat"} | 3.7 s |
| what is this file | get_selected_file | get_selected_file | {} | 2.5 s |
| open github.com | open_url | open_url | {"url":"github.com"} | 3.3 s |
| open the jarvis project folder in vs code | find_file or vscode_open | vscode_open | {"path":"jarvis project folder"} | 2.7 s |
| what's reliance trading at | market_data | market_data | {"query":"Reliance"} | 2.7 s |
| price of apple stock | market_data | market_data | {"query":"Apple"} | 2.6 s |
| how is the nifty doing today | market_data | market_data | {"query":"Nifty 50"} | 4.9 s |
| bitcoin price in rupees | crypto_price | crypto_price | {"coin":"bitcoin","currency":"rupees"} | 6.0 s |
| convert 100 dollars to rupees | convert_currency | convert_currency | {"amount":100,"from_currency":"dollars","to_currency":"rupee | 6.2 s |
| what's the weather tomorrow | weather | weather | {"day":"tomorrow","place":null} | 3.0 s |
| is it going to rain in mumbai today | weather | weather | {"day":"today","place":"Mumbai"} | 3.2 s |
| summarize https://www.python.org/about/ | fetch_page | fetch_page | {"url":"https://www.python.org/about/"} | 4.1 s |
| set the volume to 30 | set_volume | set_volume | {"level":30} | 2.7 s |
| make the screen dimmer | set_brightness | set_brightness | {"change":-10} | 2.5 s |
| lock my laptop | lock_screen | lock_screen | {} | 2.4 s |
| take a screenshot | screenshot | screenshot | {} | 2.9 s |
| what did I copy | clipboard_read | **clipboard_history** | {"count":5} | 3.2 s |
| set a timer for 5 minutes | set_timer | set_timer | {"minutes":5} | 3.0 s |
| remind me in 10 minutes to stretch | set_reminder | set_reminder | {"at":null,"in_minutes":10,"message":"stretch"} | 4.2 s |
| type hello world in notepad | type_text | type_text | {"app":"notepad","text":"hello world"} | 4.7 s |
| click the File menu in notepad | click | click | {"app":"notepad","target":"File"} | 4.7 s |
| maximize notepad | arrange_window | arrange_window | {"place":"maximize","app":"notepad"} | 3.9 s |
| put chrome on the left half | arrange_window | arrange_window | {"app":"chrome","place":"left"} | 4.4 s |
| show me the desktop | arrange_window | arrange_window | {"app":"everything","place":"minimize"} | 4.4 s |
| how much battery do I have | pc_status | pc_status | {} | 2.5 s |
| switch to dark mode | set_theme | set_theme | {"mode":"dark"} | 3.0 s |
| keep the pc awake for two hours | keep_awake | keep_awake | {"minutes":120,"stop":false} | 4.1 s |
| open bluetooth settings | open_settings | open_settings | {"page":"bluetooth"} | 3.6 s |
| restart the computer | power | power | {"action":"restart"} | 4.0 s |
| start study mode | start_mode | start_mode | {"name":"study"} | 6.4 s |
| I'm done studying, exit this mode | end_mode | end_mode | {} | 2.5 s |
| make the selected text more formal | rewrite_selection | rewrite_selection | {"instruction":"make the selected text more formal"} | 4.4 s |
| turn on night light in settings | operate_app | operate_app | {"app":"settings","task":"turn on night light"} | 8.9 s |
| in paint, make the canvas 800 by 600 | operate_app | operate_app | {"task":"make the canvas 800 by 600","app":"paint"} | 6.0 s |
| in word, change the page margins to narrow | operate_app | operate_app | {"app":"word","task":"change the page margins to narrow"} | 6.0 s |
| press ctrl s in notepad | press_keys | press_keys | {"app":"notepad","keys":"ctrl+s"} | 6.6 s |
| what does the notepad window say | read_window_text | read_window_text | {"app":"notepad"} | 4.5 s |
| message mom that I'll be late | send_whatsapp | send_whatsapp | {"contact":"Mom","message":"I'll be late"} | 5.3 s |
| tell Ravi on whatsapp that the meeting moved to 5 | send_whatsapp | send_whatsapp | {"contact":"Ravi","message":"the meeting moved to 5"} | 5.7 s |
| send a whatsapp to dad saying I reached home | send_whatsapp | send_whatsapp | {"contact":"dad","message":"I reached home"} | 5.0 s |
| search amazon for wireless earbuds in your browser | browser_open or browser_type | **search_site** | {"site":"amazon","query":"wireless earbuds"} | 4.4 s |
| open github.com in your browser so you can sign me in | browser_open | browser_open | {"url":"github.com"} | 3.8 s |
| on the page in your browser, click today's deals | browser_click or browser_read | browser_click | {"target":"today's deals","app":"browser"} | 5.0 s |
| what does the page in your browser say | browser_read | browser_read | {} | 2.5 s |
| read my notifications | read_notifications | read_notifications | {"person":"Ravi"} | 3.0 s |
| take notes of our budget meeting | start_notes | start_notes | {"title":"Budget Meeting"} | 3.5 s |
| what were the action items from the last meeting | meeting_notes | meeting_notes | {"about":"action items","show":true,"which":"latest"} | 7.7 s |
| what did they say about the price in the meeting | meeting_notes | meeting_notes | {"show":true,"which":"latest","about":"price"} | 6.8 s |
| what time is it | tell_time | **speak** | {"text":"It is currently 10:30 AM."} | 5.8 s |
| anything new from Ravi | read_notifications | read_notifications | {"person":"Ravi"} | 3.0 s |
| did mom message me | read_notifications | **read_notifications** | {"function":"read_notifications","arguments":{"person":"Mom" | 2.8 s |
| remember that my manager is Ravi | remember | remember | {"fact":"The user's manager is Ravi","about":"user"} | 4.8 s |
| what do you remember about me | list_memories | list_memories | {} | 2.7 s |
| forget that my manager is Ravi | forget | forget | {"what":"my manager"} | 3.2 s |
| forget what I asked about docker | forget_history | forget_history | {"about":"docker","when":"today"} | 3.4 s |
| delete yesterday's commands | forget_history | forget_history | {"about":"yesterday's commands","when":"yesterday"} | 3.8 s |
| clear my command history | forget_history | forget_history | {"about":"everything","when":"today"} | 3.6 s |
| what did I copy earlier | clipboard_history | clipboard_history | {"count":5} | 3.1 s |
| put the second last thing I copied back on the clipboard | clipboard_restore | clipboard_restore | {"position":2} | 2.9 s |
| start a 50 minute focus session | focus_start | focus_start | {"object":{},"minutes":50} | 3.2 s |
| how long is left in my focus session | focus_status | focus_status | {} | 2.7 s |
| search youtube for lofi music | search_site | **(no tool)** |  | 5.6 s |
| open wikipedia and search for alan turing | search_site | search_site | {"site":"wikipedia","query":"alan turing"} | 6.4 s |
| find running shoes on amazon | search_site | search_site | {"site":"amazon","query":"running shoes"} | 5.2 s |
| call mom | call_contact | call_contact | {"contact":"mom"} | 3.5 s |
| phone ravi please | call_contact | call_contact | {"contact":"ravi"} | 4.3 s |
| could you end this call for me | hang_up | hang_up | {} | 3.2 s |
| could you skip to the next track | media_control | media_control | {"action":"next"} | 3.9 s |
| resume the song I was listening to | media_control | **media_control** | {"action":"resume"} | 4.2 s |
| pause the video in brave | media_control | media_control | {"action":"pause"} | 4.0 s |
| which song is playing right now | now_playing | now_playing | {} | 3.6 s |
| any new email | read_mail | read_mail | {"sender":null,"unread_only":true} | 5.0 s |
| check my emails from ravi | read_mail | read_mail | {"sender":"ravi","unread_only":true} | 5.9 s |
| read the email about the project update | read_email or read_mail | read_email | {"message":"the project update"} | 4.3 s |
| reply to ravi's email that I'll send the report tonight | read_email or read_mail or reply_email | reply_email | {"text":"Thanks for the update. I'll send the report tonight | 8.8 s |
| what's on my calendar today | calendar_events | calendar_events | {"day":"today"} | 3.7 s |
| what's my next meeting | calendar_events | calendar_events | {"day":"next"} | 3.8 s |
| am I free on friday | calendar_events | calendar_events | {"day":"friday"} | 4.4 s |
| what's on my screen | look_at_screen or read_screen | look_at_screen | {} | 4.5 s |
| read my screen to me | read_screen | **speak** | {"read":"text"} | 4.0 s |
| what did I ask about docker last week | recall | recall | {"about":"docker","when":"last week"} | 4.2 s |
| close spotify in 20 minutes | schedule_app | schedule_app | {"name":"spotify","action":"close","at":null,"in_minutes":20 | 8.9 s |
| open vs code at 9 tomorrow | schedule_app | **schedule_app** | {"at": "tomorrow 9", "name": "VS Code"} | 6.8 s |
| what did I note yesterday | read_notes | read_notes | {"day":"yesterday"} | 5.1 s |
| open my notes | open_notes | open_notes | {"day":"today"} | 4.9 s |
| add groceries and 450 to my budget sheet | add_sheet_row | add_sheet_row | {"sheet":null,"values":["Groceries","450"],"file":"budget"} | 7.0 s |
| show 18 percent of 2400 in the calculator | calculator_show | calculator_show | {"expression":"18/100*2400"} | 6.6 s |
| open my resume | find_file or open_file | open_file | {"path":"my resume"} | 4.9 s |
| what's on my screen | look_at_screen or read_screen | look_at_screen | {} | 3.6 s |
| what does this error on my screen mean | look_at_screen | look_at_screen | {"question":"what does this error on my screen mean"} | 7.5 s |
| what's new in AI today | ai_news | ai_news | {"refresh":true} | 4.3 s |
| any tech news | ai_news | ai_news | {"refresh":true} | 3.0 s |
| find my phone | ring_phone | ring_phone | {"ring": true} | 2.9 s |
| send the clipboard to my phone | send_to_phone | send_to_phone | {"item":"clipboard"} | 4.7 s |
| send my resume to my phone | send_to_phone | send_to_phone | {"item":"resume"} | 4.4 s |
| notify my phone that the download is done | notify_phone | notify_phone | {"message":"The download is complete.","title":"Download","v | 5.1 s |
| remind me on my phone at 7 pm to call the bank | set_reminder | set_reminder | {"in_minutes":null,"message":"call the bank","on_phone":true | 5.6 s |
| when did I last ask you about the weather | recall | recall | {"about":"the weather"} | 3.0 s |
| give me a rundown of my day | briefing | briefing | {"type":"briefing"} | 2.8 s |
| what have I got lined up tomorrow | calendar_events | calendar_events | {"day":"tomorrow"} | 2.9 s |
| anything booked for friday evening | calendar_events | calendar_events | {"day":"friday"} | 2.8 s |
| is it going to pour in mumbai later | weather | weather | {"day":"today","place":"Mumbai"} | 3.1 s |
| it's too loud, bring it down | set_volume | set_volume | {"change":-10} | 2.5 s |
| has anybody tried to reach me | read_mail or read_notifications | read_notifications | {"person":"you"} | 2.7 s |
| drop my sister a line saying I'm home | send_whatsapp | send_whatsapp | {"contact":"sister","message":"I'm home"} | 5.2 s |
| could you pull up my chat with Ravi in whatsapp | whatsapp_open | whatsapp_open | {"chat":"Ravi"} | 6.0 s |
| which whatsapp chats have I not read yet | whatsapp_read | whatsapp_read | {"chat":"","count":20} | 10.5 s |
| what are they saying in the college group chat | whatsapp_open or whatsapp_read | whatsapp_read | {"chat":"college group chat"} | 6.6 s |
| answer in this whatsapp chat that I'll be there at six | whatsapp_reply | whatsapp_reply | {"chat":"Ravi","message":"I'll be there at six"} | 11.3 s |
| I want a fresh claude session for my portfolio project | claude_new | claude_new | {"project":"portfolio","chat":false,"session":"new"} | 7.3 s |
| can you scroll this page down a little | scroll | scroll | {"app":"front","direction":"down","pages":0.4} | 11.0 s |
