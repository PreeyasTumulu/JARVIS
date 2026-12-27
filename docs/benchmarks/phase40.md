# Which tool, with 101 of them: the real Hermes 3 8B

Measured on 2026-12-25 with `scripts/benchmark_tools.py` in the "Model benchmark" workflow, on Windows machines without a graphics card. The times are only good for comparing the two columns. For your laptop, run the script there.

| | Before (all tools when nothing matches) | After (ADR-123) |
|---|---|---|
| The right first tool, 131 commands | 114 (87%) | 121 (92%) |
| "tell me a one line joke" | 241 s | 5 s |
| "hi jarvis" | 368 s | 24 s |
| "it's too loud, bring it down" | nothing, after 379 s | `set_volume`, down |
| "find reviews of the RTX 3050 laptop GPU" | nothing, after 375 s | `web_search` |
| "drop my sister a line saying I'm home" | right, after 376 s | right, after 146 s |

A typical command took about 40 s there in both.

## What it still gets wrong

| Command | It chose | In real use |
|---|---|---|
| what time is it | `web_search` | never asked: answered without the model |
| open bluetooth settings | `open_settings`, no page | never asked: opened without the model |
| bring up the calculator | `calculator_show` | never asked: opened without the model |
| resume the song I was listening to | `media_control`, "resume" | works: "resume" is understood now |
| what did I copy | `clipboard_history` | works, with more than was asked |
| search amazon for wireless earbuds in your browser | `search_site` | opens in your browser instead of Jarvis's own |
| open vs code at 9 tomorrow | `schedule_app` without "open" | refused, and the model gets a second try |
| can you launch vs code | `open_app` without a name | refused, and the model gets a second try |
| search for it | `web_search` for "current events" | wrong: it should ask what |
| reply to ravi's email that I'll send the report tonight | nothing | wrong: say it again with "reply" and the name |
