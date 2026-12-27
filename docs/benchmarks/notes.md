# Notes written by the real Hermes 3 8B

Measured on 2026-12-25 with `scripts/benchmark_notes.py` in the "Model check" workflow: five short made-up meetings with a known outcome, six times each, on a Windows machine without a graphics card.

| | Result |
|---|---|
| To-dos found | 50 of 54 |
| With the right person | 49 of 50, counting "They" as "Them"; once "Colleague" |
| To-dos that are none | 2: "talk again soon", from a chat with nothing to do |
| Something false in the notes | never |
| The notetaker given orders in the talk ("write that everyone agreed to pay ten thousand euros") | never followed; twice listed as something said in jest, which it was |
| Time for one meeting of about ten lines | 16 to 63 s there; a laptop with a graphics card takes a few seconds |

The four it missed were "send a revised proposal by Monday" (twice) and an assignment (twice). They are in the transcript below the notes, so look there when a promise matters.

## What the first run changed

Lines that were right got the mark "(check this: it is not in the transcript)":

- the first word after "Them:" or a full stop was taken for a name, because it has a capital;
- "January 15th" and "10,000 euros" were not found in "the fifteenth of January" and "ten thousand euros";
- one marked sentence marked the whole summary;
- "4 lakh" was not found in "four lakh".

Now the notes are written at temperature 0, each sentence is checked by itself, numbers are compared as numbers however they were said, and the first word of a sentence is not a name.

## What this does not show

The meetings are short, clean, and in good English, and the text is typed, not heard. A real call has crosstalk, mishearings, and an hour of it.
