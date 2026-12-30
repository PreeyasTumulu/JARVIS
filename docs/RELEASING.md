# Releasing

How the built phases become a release. Nothing here runs by itself: each step happens after the hands-on review.

## The branches

Each `phase/<n>-<name>` branch starts from the one before it, so the last one contains all of them. Phases 0 to 18 are merged to `main` as one merge commit (`Merge phases 4 to 18`), and Phases 19 to 32 as a second (`Merge phases 19 to 32`, 2026-11-07). Phases 33 to 40 followed as a third (`Merge phases 33 to 40`, 2026-12-27). Phases 0 to 3 are tagged, `v0.0.1` to `v0.3.0`, and `v1.29.0` holds everything up to Phase 42. Phase 43 is on `main` as 1.30.0, without a tag yet. Later phases start from `main`, stacked the same way.

## After the review

1. Fix what the review finds on the last phase branch, with CI green.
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

4. On GitHub, create a release from the tag with that version's CHANGELOG.md section as its notes.

Older versions (0.4.0 to 1.7.0) stay as entries in the changelog; tagging them afterwards is optional, on the last commit of each phase branch.

## v1.38.0 (Phase 51, not merged)

On `phase/51-claude-by-voice`, which starts from `phase/50-works-with-you`. The eight steps in ROADMAP.md, Phase 51. Claude's microphone and Remote Control were never switched by Jarvis on the real app, so steps 5 to 8 matter most.

## v1.37.0 (Phase 50, not merged)

On `phase/50-works-with-you`, which starts from `phase/49-living-notch`, so it brings Phases 44 to 49 with it. The nine steps in ROADMAP.md, Phase 50.

## v1.36.0 (Phase 49, not merged)

On `phase/49-living-notch`, which starts from `phase/48-everyday-work`. The eight steps in ROADMAP.md, Phase 49. It is the first version that loads the graphics driver, so let it run for a day (R105).

## v1.35.0 (Phase 48, not merged)

On `phase/48-everyday-work`, which starts from `phase/47-sees-what-it-did`. The nine steps in ROADMAP.md, Phase 48. Steps 6 to 8 are the first contact with the real Gmail and Google Calendar pages.

## v1.34.0 (Phase 47, not merged)

On `phase/47-sees-what-it-did`, which starts from `phase/46-what-you-mean`. The nine steps in ROADMAP.md, Phase 47.

## v1.33.0 (Phase 46, not merged)

On `phase/46-what-you-mean`, which starts from `phase/45-your-browser`. The nine steps in ROADMAP.md, Phase 46.

## v1.32.0 (Phase 45, not merged)

On `phase/45-your-browser`, which starts from `phase/44-your-apps`. The eight steps in ROADMAP.md, Phase 45.

## v1.31.0 (Phase 44, not merged)

On `phase/44-your-apps`. The eight steps in ROADMAP.md, Phase 44, come first; steps 5 and 6 are the ones that matter, because they send a message.

## v1.30.0 (on `main` since 2026-12-28, Phase 43, not tagged)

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
