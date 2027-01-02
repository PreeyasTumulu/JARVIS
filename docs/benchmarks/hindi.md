# Hindi and Hinglish, measured

Run on 2027-01-02. Design: ADR-173 in [DECISIONS.md](../DECISIONS.md), limits: R110 in [RISKS.md](../RISKS.md).

`scripts/benchmark_hindi.py` goes the whole way a command goes in Jarvis: both ears, the choice between them, and the rules. It runs on GitHub (`.github/workflows/hindi.yml`), because the voices and the recordings are not to be on your PC.

| What is played | From | Licence |
|---|---|---|
| 99 commands, and 45 more that the rules had never seen | three Hindi computer voices (Piper) | MIT |
| 50 English commands | two English computer voices, and the same three Hindi ones | MIT |
| Hindi and English sentences, read by people | [FLEURS](https://huggingface.co/datasets/google/fleurs) | CC BY 4.0 |
| Hinglish from software lessons | [OpenSLR 104](https://www.openslr.org/104/) | CC BY-SA 4.0 |
| Indian English from university lectures | [NPTEL](https://github.com/AI4Bharat/NPTEL2020-Indian-English-Speech-Dataset) | CC BY-SA |

**No person has said these commands yet.** Computer voices are the easy and the hard part at once: no noise, but they read short English words in Hindi sentences badly.

## Which model

| Model | Size | For one command, on a processor | Commands right, of 297 | Tells Hindi from English |
|---|---|---|---|---|
| Whisper `small.en`, as before | there already | | 0 | no |
| **Shruti** (chosen) | 32 MB | 340 ms | 188, and 253 with the matching by sound | yes |
| IndicConformer Hindi | 138 MB | 830 ms | 276 with the matching by sound | no |

IndicConformer hears more, but it writes every English command in Hindi letters, so Jarvis could not know which ear to believe. It is also four times as large and more than twice as slow.

## Commands

| | Right | Another command | Not understood |
|---|---|---|---|
| The 99 commands, three voices, new recordings | 240 of 297 (81%) | 13 | 44 |
| **45 sentences that nothing was tuned to,** three voices, first try | **97 of 135 (72%)** | 11 | 27 |
| the same recordings after the misses were looked at | 124 of 135 (92%) | 6 | 5 |
| **The code as it is now,** recorded anew: the 99 commands | 251 of 297 (85%) | 6 | 40 |
| and the 45 sentences | 119 of 135 (88%) | 3 | 13 |

- **The second row is the honest one.** The rules and the matching by sound were written while looking at recordings of the first list, and the third row shows the same for the second.
- **What goes wrong is mostly one English word:** "volume bees percent" came out as "volume bs par send", "laptop" as "lack top", "wifi" as "y file". Such words are put right where they come out wrong the same way each time.
- **"Another command"** is mostly "open buga" for "open Google": nothing by that name is found, and Jarvis says so.

## English stays English

How many of 100 pieces, cut out of the middle of a sentence, are taken for Hindi:

| | Only the model's own certainty | With Jarvis's rule |
|---|---|---|
| English commands, English voices | 0 | 0 |
| English commands, Hindi voices | 57 | 2 |
| People reading English, 1.5 s and 3 s | 23 and 11 | 7 and 1 |
| People speaking Indian English, 1.5 s and 3 s | 29 and 17 | 3 and 4 |
| People reading Hindi, 1.5 s and 3 s | 97 and 100 | 69 and 87 |

The rule: a whole command in Hindi always counts. Any other sentence needs a word that only Hindi has, and Whisper's average certainty has to be below -0.8. That costs some real Hindi that is not a command, mostly pieces of one and a half seconds without any everyday word in them. The voices say everything a little differently each time: in the last run 6 of 150 English commands in Hindi voices were taken for Hindi, and one of them became "open stad", which finds nothing. In about 850 pieces of speech that were no command, one became one: "raily ko bolo freezing", which asks before it sends anything.
