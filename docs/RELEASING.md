# Releasing

How the built phases become a release. Nothing here runs by itself: each step happens after the hands-on review.

## The branches

Each `phase/<n>-<name>` branch starts from the one before it, so the last one contains all of them. Phases 0 to 18 are merged to `main` as one merge commit (`Merge phases 4 to 18`), and Phases 19 to 32 as a second (`Merge phases 19 to 32`, 2026-11-07). Phases 33 to 40 followed as a third (`Merge phases 33 to 40`, 2026-12-27). Phases 0 to 3 are tagged, `v0.0.1` to `v0.3.0`, and `v1.29.0` holds everything up to Phase 42. Phase 43 came to `main` as 1.30.0, without a tag. Phases 44 to 51 followed as a fourth merge (`Merge phases 44 to 51`, 2026-12-30), tagged `v1.38.0`. Phases 52 to 61 and 62 to 64 came as a fifth and a sixth on 2027-01-02, without a tag. Later phases start from `main`, stacked the same way.

## After the review

1. Fix what the review finds on the last phase branch, with every check green. Most checks start only when their files change, so the newest commit does not show them all. This asks GitHub for the newest run of each, and says "It may be merged." or "Not yet.":

   ```powershell
   uv run python scripts/merge_check.py phase/<n>-<name>
   ```

2. Merge it into `main` in one go. Because the branches are stacked, this brings every phase:

   ```powershell
   git checkout main
   git pull
   git merge --no-ff phase/<n>-<name> -m "Merge phases <first> to <n>"
   git push
   ```

3. Tag the release on `main` (the version in `pyproject.toml` and `src/jarvis/__init__.py`), and move the `[Unreleased]` notes in CHANGELOG.md under it first:

   ```powershell
   git tag -a v<version> -m "Jarvis <version>"
   git push origin v<version>
   ```

4. On GitHub, create a release from the tag with that version's CHANGELOG.md section as its notes. The Installer workflow attaches `JarvisSetup-<version>.exe`; look whether it did.

Older versions (0.4.0 to 1.7.0) stay as entries in the changelog; tagging them afterwards is optional, on the last commit of each phase branch.

## v2.5.0 (on `phase/65-finishes-tasks`, not merged)

No new package. Then part 10 of [TESTLIST.md](TESTLIST.md).

## v2.4.0 (on `main`, no tag)

One new package (`onnx-asr`): `uv sync --extra voice --extra piper --extra gpu`. Then part 9 of [TESTLIST.md](TESTLIST.md).

## v2.3.0 (on `main`, no tag)

Nothing to do by hand. Try part 8 of [TESTLIST.md](TESTLIST.md) with the apps you have.

## v2.2.0 (on `main`, no tag)

Nothing to do by hand: the model is mended at the first start. Try the five lines "Sooner" in [TESTLIST.md](TESTLIST.md), part 7.

## v2.1.0 (on `main` since 2027-01-02, not tagged, waits for the user's test)

It holds everything from 1.39.0 on. What to do, in this order:

1. [TESTLIST.md](TESTLIST.md), and the fixes that come out of it.
2. Tag it, as above, with the notes of all versions since 1.38.0. In the CHANGELOG the date of 2.1.0 becomes the day of the release. 2.0.0 gets no tag of its own.
3. **Before the release:** the Android key and its two secrets, and the variable `ANDROID_SIGNED` with the value `yes` ([SIGNING.md](SIGNING.md)). Later would mean that everybody has to install the app again.
4. Publish the release on GitHub. The installer and the app are built, tried, and attached by themselves, in about half an hour. Until then no installed Jarvis sees the release.
5. Open the installer from the release once yourself. It is unsigned, so Windows warns.
6. Then SignPath, the website, the video, and the issues ([PLAN.md](PLAN.md), section 8).

## v1.46.0 (part of v2.1.0)

The seven steps in ROADMAP.md, Phase 59. Attach the APK from the Android workflow to the release.

## v1.45.0 (part of v2.1.0)

The seven steps in ROADMAP.md, Phase 58, with your own phone. Attach the APK from the Android workflow to the release.

## v1.44.0 (part of v2.1.0)

The six steps in ROADMAP.md, Phase 57. Nobody can get the installer before there is a release: publishing one makes GitHub build the file, try it, and attach it, which takes about half an hour. Until it is attached, no installed Jarvis sees the release.

## v1.43.0 (part of v2.1.0)

The eight steps in ROADMAP.md, Phase 56.

## v1.42.0 (part of v2.1.0)

The six steps in ROADMAP.md, Phase 55.

## v1.41.0 (part of v2.1.0)

The nine steps in ROADMAP.md, Phase 54. Step 3 downloads 32 MB after your yes.

## v1.40.0 (part of v2.1.0)

The ten steps in ROADMAP.md, Phase 53. Steps 4 and 6 need a second person.

## v1.39.0 (part of v2.1.0)

The nine steps in ROADMAP.md, Phase 52. Above all step 3, with your ten hardest names.

## v1.38.0 (tagged 2026-12-30, Phases 43 to 51)

It holds the versions 1.30.0 to 1.37.0 too, which have no tags of their own. The user ran the 26 steps in [TESTLIST.md](TESTLIST.md) on 2026-12-30, and all were fine.

What the short list left out is in HANDTESTS.md, under "Still open" of each phase. It is the first version that loads the graphics driver, so let it run for a day (R105).

## v1.30.0 (on `main` since 2026-12-28, Phase 43, part of v1.38.0)

This file said it was tagged, but the tag was never made. Still to be written down: the eight steps in ROADMAP.md, Phase 43, with your own voice. Above all step 3, five minutes of talk with somebody, and step 6, a film on the speakers.

## v1.29.0 (tagged 2026-12-27, Phases 33 to 42)

Tagged at the user's request before the hands-on tests below, which are still open.

`phase/36-notch`, `phase/37-live-control`, `phase/38-everyday-controls`, `phase/39-android`, and `phase/40-fast-voice` each start from the one before, on top of `phase/35-faster-local`, so the last one holds everything. They were merged into `main` on 2026-12-27, before the hands-on tests. Do the first six rows before tagging: this is the first time that code meets a real desktop and a real phone.

| Phase | Item |
|---|---|
| 40 | The six steps in ROADMAP.md, Phase 40: the key that opens Jarvis, dictation, your own words, one real call with the notetaker |
| 36 | `uv run jarvis notch demo`: position, sharpness, clicks reach the window below. Then one spoken command with `jarvis serve --wake` |
| 36 | Take a screenshot while the notch shows: it should not be in it |
| 37 | "In Paint, make the canvas 800 by 600", once to the end and once stopped with the mouse |
| 38 | The six commands in ROADMAP.md, Phase 38, and the benchmark |
| 39 | The APK on your phone: ROADMAP.md, Phase 39, steps 1 to 5 |
| 19.5 | A reminder that falls due while the PC is locked: only "something is waiting" while locked, the reminder after unlock (the microphone closing while locked passed on 2026-11-09, H.4) |
| 20.5 | Clipboard history: "the second last thing I copied" with a real Ctrl+V (deferred by the user on 2026-11-09; needs `[clipboard] history = true` in local.toml) |
| 29 | "Send the clipboard to my phone" (deferred with 20.5); optionally an ntfy topic, then a phone reminder arrives there too (ADR-104) |
| 17 | A real WhatsApp call ("call Amma") and "hang up", with someone who expects it |
| 25 | `claude mcp add jarvis -- uv run --directory <repo> jarvis mcp serve`, then ask Claude Code for the weather |
| 27 | Spotify keys in `.env`; Docker Desktop running with a `[docker.projects]` entry; an `[ssh.profiles]` entry |
| 28 | "What's on my screen" on your real screen, by voice |
| 34 | `claude auth login` first (the CLI's sign-in had expired), then "tell Claude in jarvis to ..." with a yes to the edit by voice, "open Claude for jarvis", and "... so I can watch"; "run the jarvis code in Docker" with your own runner |
| 35 | Select text in your own app, then "make this more formal" by voice: check the card, say yes, Ctrl+Z; also "fix the grammar" and "translate this to Hindi" |
| 30 | `ui-demos`: "Use my microphone" with your own microphone; `/review-animations` on `chat.html` if you want that report |

Passed on 2026-11-09 (docs/HANDTESTS.md, H.1 to H.6): the mic button with voice on and "open Jarvis" by voice (32), "stop" during a spoken reply (24), the microphone closing while locked (19.5), pairing the phone, "find my phone", and a phone reminder (29). The phone reminder fix (ADR-104) is on `phase/33-hands-on-fixes`.

Then move the `[Unreleased]` section of CHANGELOG.md under `## [1.29.0] - <date>`, commit, and:

```powershell
git tag -a v1.29.0 -m "Jarvis 1.29.0"
git push origin v1.29.0
```

Create the GitHub release from the tag, with that CHANGELOG section and the one for 1.22.0 as the notes, `docs/demo.gif` at the top, and the APK from the Android workflow attached and marked as a preview.

## Every release

- `uv run pytest`, `uv run pytest tests/e2e -m llm`, and `uv run python scripts/benchmark_tools.py` on a laptop with Ollama, so the scenarios and the benchmark reflect the real model.
- `.\install.ps1 -DryRun` on a clean checkout.
- `uv run python scripts/check_personal.py` and `scripts/check_dashes.py` pass (CI runs both).
- The version in `pyproject.toml`, `src/jarvis/__init__.py`, CHANGELOG.md, and the README status line agree.
