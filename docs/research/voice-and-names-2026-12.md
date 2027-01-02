# Your voice and your names: Wispr Flow, Siri, and what Jarvis does today

**Since then:** the names were built as Phase 52 and the voice as Phase 53. "Today" below is the morning of 2026-12-30.

2026-12-30. Asked for by the user: Jarvis should learn one person's voice from about five spoken
sentences, as Siri does, stay light, and stop getting Indian names wrong, above all in WhatsApp.
Everything measured here used made-up names and Windows' two Indian English voices, never a real
chat or contact.

## In short

1. **Jarvis is told no names.** Whisper gets the names in Jarvis's own contact book, and the book
   on the user's PC is empty. The names of WhatsApp chats never reach it. This is the main fault.
2. **What it heard is then compared by spelling.** "Karthik" heard as "Cartique" is another word.
3. **A second listen fixes most of it, with no download.** Listen once, pick the 20 names that
   sound nearest, listen again with only those in mind. 38 of 80 names right today, 71 of 80 then.
4. **It has to ask when it is unsure.** A list makes Whisper hear a name that was not said. With
   "Did you mean Karthik?" no wrong chat was opened for anybody who was in the list.
5. **Wispr Flow does not train a model per person.** Its pages describe a personal dictionary, the
   names on the screen, and one shared model that learns from everybody who allows it. The first
   two can be had here, on the PC. The third needs a company's data.
6. **Siri's five sentences do not teach it your accent.** They teach it whose voice it is. Both are
   worth having, and they are two separate pieces of work.

## How Wispr Flow does it

From its own pages, so the figures are the company's.

| What | How | Here |
|---|---|---|
| Your names and words | A dictionary you fill in, and on the PC some words you correct are added by themselves ([accents](https://wisprflow.ai/dictation-blogs/best-dictation-apps-for-accents-and-multilingual-users)). It goes to the recognizer with every dictation ([Canto-1](https://wisprflow.ai/canto-1-results)); of each list of corrections, the 200 edited last ([dictionary](https://docs.wisprflow.ai/articles/4052411709-teach-flow-your-words-with-the-dictionary)) | `dictation.words` is filled in by hand and nothing is learned |
| Names on the screen | It reads a little text from the app you dictate into, to spell names right ([context](https://docs.wisprflow.ai/articles/4678293671-feature-context-awareness)) | not done |
| When to believe the list | The hard part, they say. The model was trained with wrong names mixed in, because it took over wrong ones ([Canto](https://wisprflow.ai/canto)) | the same fault showed up here; Jarvis asks instead |
| Better with every week | Two things: your dictionary grows, and corrections of people who share their data train the one model for all ([Canto](https://wisprflow.ai/canto)). A model on the PC for one person's style is described as something to work out ([challenges](https://wisprflow.ai/research/technical-challenges)) | the first is possible, the second is not |
| Accents | Several readings are compared and the likeliest wins; strong or mixed accents can still go wrong ([languages](https://wisprflow.ai/research/supporting-languages)) | one reading, and a careful second one when unsure |
| Hinglish | A separate choice that you make by hand. It is not detected. Hindi comes out in Latin letters ([languages help](https://docs.wisprflow.ai/articles/3191899797-use-flow-with-multiple-languages)) | English only |
| Where | In the cloud ([challenges](https://wisprflow.ai/research/technical-challenges)) | on the PC |

Two of their pages disagree: in January 2026 several recognizers side by side, in November 2026 one
model in their place. The later one is taken here.

## How Siri does it

[Apple, 2018](https://machinelearning.apple.com/research/personalized-hey-siri), so today's may
differ. You say five phrases: "Hey Siri" three times and two short sentences with it. Each becomes
a row of 100 numbers that describe the voice, not the words. A new "Hey Siri" is compared with all
of them, and the average must be high enough. Every accepted one is added until there are 40, so it
improves with use. The sound of the phrase is kept, so the numbers can be made again when the model
changes. Their weak points: noisy rooms, and a stranger accepted early spoils the profile.

Jarvis has half of this already (ADR-064): `jarvis voice --train-wake` teaches "Hey Jarvis" your voice.
It is a command in a terminal, and it covers the wake word only. Hands-free commands are taken from
anybody.

## What was measured

40 common Indian names, two voices (Windows' Heera and Ravi), light noise, a list of 184 made-up
chats, `small.en` as on the user's PC. "Open the chat with ...", "open ...'s chat on WhatsApp".

| | right | asks which | not found | wrong chat |
|---|---|---|---|---|
| Today | 38 | 2 | 39 | 1 |
| Match by sound only | 49 | 1 | 28 | 2 |
| Second listen, 20 nearest names, no questions | 71 | 0 | 5 | 4 |
| **Second listen, and ask when unsure** | **46 at once, 25 after "Did you mean ...?"** | 4 with the wrong name | 5 | **0** |

The same with the person **not** in the list, where any name is wrong: without questions 19 of 80
opened somebody else's chat, with them 3 (Deepika to Deepak, Hrithik to Ritika, Pranathi to
Praneeth), 16 asked about the wrong name, 61 said not found.

- **Heard today:** "Cartique" (Karthik), "Rugby Interest" (Raghavendra), "Wincutesh" (Venkatesh),
  "Luxme" (Lakshmi), "heretic" (Hrithik), "the occurrence" (Uday Kiran). All six come out right
  the second time.
- **Still missed:** Vaishnavi and Abhishek with both voices; Dheeraj, Chaitanya, Karthik, and Pranathi
  with one. The names nearest in sound did not include them, or it stayed unsure. Here learning has to help: once you said who was meant, the
  same mishearing goes to that person.
- **How many names to offer:** the right one is among the nearest 8 in 68 of 80, 20 in 74, 40 in 79.
- **Common Indian names as a hint in every first listen** gave 38 exact spellings instead of 29.
  Cheap, and it needs no list.
- **`base.en`**, a third of the size: 32 today, 63 with a second listen of 8 names. The list
  matters more than the size of the model.

**What this does not show.** Two computer voices are not a person in a room. The limits were set on
the same 80 clips they are judged by. The time was measured on the processor (1.3 to 1.7 s for the
second listen), not on the graphics card Jarvis uses. The user's own voice decides.

## What else is out there

| Option | Size | Verdict |
|---|---|---|
| Voice check, [WeSpeaker ResNet34](https://huggingface.co/pyannote/wespeaker-voxceleb-resnet34-LM) | [26.5 MB](https://huggingface.co/csukuangfj/speaker-embedding-models/tree/main) | fits: CC BY 4.0, runs on `onnxruntime`, which is already there. Short commands are hard: [another study](https://arxiv.org/pdf/2004.02863) with this kind of network has about 9 percent errors at one second and 7 at two. A filter, not a lock |
| Hindi and Hinglish, [Whisper-Hindi2Hinglish-Swift](https://huggingface.co/Oriserve/Whisper-Hindi2Hinglish-Swift) | 73 M parameters | writes Hindi in Latin letters, Apache 2.0. Its own figures are 35 to 65 percent of words wrong: not good enough for commands as it is |
| The same, [Apex](https://huggingface.co/Oriserve/Whisper-Hindi2Hinglish-Apex) | 0.8 B parameters | better (30 to 48 percent), too big beside the language model on a 4 GB card |
| Very small Indian models ([Shruti](https://huggingface.co/udgamlabs/Shruti), [AksharSTT](https://akshar.byteknotlabs.com/), [lipi-hn](https://huggingface.co/hitl-systems/lipi-hn)) | 14 to 30 MB | new, judged only by their makers. Worth a test of their own |
| Whisper large | 1.5 B parameters | about 7 percent of words wrong on Indian English ([Svarah](https://github.com/AI4Bharat/Svarah)); too big and slow here |
| Training Whisper on your voice | gigabytes of tools | no published result was found for a few minutes of one person's accent with a model this small. Not light. Not now |

No independent test of the small models on Indian English was found; one repository that promises it
could not be opened.

## The plan

Three phases, each useful alone. The first needs no download.

**A. Your names.**
- Names come from WhatsApp's chat list as Jarvis sees it, from your contacts (a `.vcf` file from the
  phone), and from the contact book. They stay in the database on the PC.
- Sound match, second listen, "Did you mean Karthik?", and a yes is remembered.
- "No, I meant Karthik" and a name you correct in dictation are remembered too.
- `jarvis names` shows what was learned and takes entries out again.
- Everywhere a person is named: WhatsApp, calls, mail, calendar. A message is still read back
  with the name before it goes, whatever was learned.
- Done when: the 80 clips give 70 or more and no wrong chat, and the user's own ten hardest names work.

**B. Your voice.**
- At the first start, and from the tray: five sentences, under a minute, on the notch. They train
  "Hey Jarvis", make the voice profile, set the microphone level, and are the first test of how
  well Whisper hears you.
- Two of the five hold names from your own list.
- The profile grows by itself up to 40 entries, only from commands that matched well.
- It only ever makes Jarvis stricter. A voice that matches never skips a question.
- Done when: a film and a second person cannot give commands in ten minutes, and the user is not
  turned away more than once in twenty.

**C. Hindi and Hinglish commands.** Test the small models on real sentences first, then decide.

## Sources

Linked above. Read on 2026-12-30.
