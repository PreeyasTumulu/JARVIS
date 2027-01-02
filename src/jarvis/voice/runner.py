"""`jarvis voice` and `jarvis setup-voice`: wire microphone, models, hotkeys, and the agent."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable, Sequence
from datetime import datetime

import numpy as np
from rich.console import Console
from rich.markup import escape

from jarvis.app import App, build_app
from jarvis.config import Settings
from jarvis.console import ConsoleChannel, ConsoleRenderer
from jarvis.core.channel import FirstAnswerChannel
from jarvis.core.everyday import fixed_phrase
from jarvis.core.head_start import HeadStart
from jarvis.core.meeting_notes import Line, Notes, write_notes
from jarvis.platform import volume
from jarvis.platform.com import run_com
from jarvis.platform.hotkeys import Hotkey, HotkeyListener, parse_hotkey
from jarvis.platform.known_folders import expand_folder
from jarvis.platform.windows import session_locked
from jarvis.tools.meetings import meetings_folder
from jarvis.tools.notes import write_note
from jarvis.voice import wake_training
from jarvis.voice.addressee import Addressee
from jarvis.voice.audio import (
    FRAME_SAMPLES,
    SILENT_RMS,
    Audio,
    AudioPlayer,
    Earcons,
    MicStream,
    list_input_devices,
    microphone_level,
    resolve_input_device,
    rms,
)
from jarvis.voice.channel import VoiceChannel
from jarvis.voice.claude_mic import ClaudeMic
from jarvis.voice.dictation import Inserter
from jarvis.voice.heard import app_names
from jarvis.voice.hindi import HindiEar
from jarvis.voice.known_voice import KnownVoice
from jarvis.voice.live import spoken
from jarvis.voice.loopback import SystemAudio
from jarvis.voice.models import ensure_piper_voice, ensure_wake_models
from jarvis.voice.my_voice import MyVoice
from jarvis.voice.notetaker import NoteTaker
from jarvis.voice.quick_ear import QuickEar
from jarvis.voice.session import VoiceSession, VoiceState
from jarvis.voice.stt import Transcriber
from jarvis.voice.talk_over import SpeechMic, TalkOver
from jarvis.voice.vad import SpeechDetector
from jarvis.voice.wake import WakeWordDetector

SECTIONS = {"dictate": "dictation", "notes": "notes"}  # where a hotkey is set
PLAYING_PEAK = 0.005  # a silent PC reads 0; a quiet passage in a film about 0.01


log = logging.getLogger(__name__)


def run_voice(settings: Settings, console: Console, *, wake: bool, verbose: bool) -> int:
    cfg = settings.voice
    wake_enabled = wake or cfg.wake_word_enabled
    try:
        hotkey_bindings(settings)
    except ValueError as exc:
        console.print(f"[red]{escape(str(exc))}. Fix [voice] in config/local.toml.[/red]")
        return 2

    voice_channel = VoiceChannel()
    channel = FirstAnswerChannel(voice_channel, ConsoleChannel(console))
    with asyncio.Runner() as runner:
        app = build_app(settings, channel)
        app.bus.subscribe(ConsoleRenderer(console, verbose=verbose))
        session = create_session(settings, app, wake_enabled=wake_enabled)
        voice_channel.attach(session)
        hotkeys: HotkeyListener | None = None
        try:
            warning = runner.run(app.llm.check())
            if warning:
                console.print(f"[yellow]{escape(warning)}[/yellow]")
            runner.run(prepare(session, settings))
            hotkeys = start_hotkeys(settings, session, runner.get_loop(), console)
            loading = runner.get_loop().create_task(load_models(session, settings, console))
            loading.add_done_callback(_report_loading(console))
            _print_banner(console, settings, wake_enabled)
            runner.run(app.start_background(session.announce, session.ring))
            runner.run(session.run())
        except KeyboardInterrupt:
            pass
        finally:
            if hotkeys is not None:
                hotkeys.stop()
            if app.services.notetaker is not None:
                runner.run(app.services.notetaker.close())
            runner.run(session.close())
            summary = session.latency_summary()
            if summary:
                console.print(f"[dim]{summary}[/dim]")
            runner.run(app.aclose())
    return 0


def hotkey_bindings(settings: Settings) -> dict[str, Hotkey]:
    """Every hotkey from config. Raises ValueError for a bad one, or one used twice."""
    cfg = settings.voice
    bindings = {"ptt": parse_hotkey(cfg.ptt_hotkey), "stop": parse_hotkey(cfg.stop_hotkey)}
    if settings.dictation.enabled:
        bindings["dictate"] = parse_hotkey(settings.dictation.hotkey)
    if settings.notes.hotkey:
        bindings["notes"] = parse_hotkey(settings.notes.hotkey)
    taken: dict[tuple[int, int], str] = {}
    for name, hotkey in bindings.items():
        other = taken.setdefault((hotkey.modifiers, hotkey.vk), name)
        if other != name:
            raise ValueError(f"'{hotkey.text}' is set for both {other} and {name}")
    return bindings


def wake_detector(settings: Settings) -> WakeWordDetector:
    cfg = settings.voice
    return WakeWordDetector(
        cfg.wake_word,
        settings.models_dir,
        verifier=cfg.wake_verifier,
        verifier_floor=cfg.wake_verifier_floor,
    )


def create_session(settings: Settings, app: App, *, wake_enabled: bool) -> VoiceSession:
    cfg = settings.voice

    def known(text: str) -> bool:
        return fixed_phrase(text) or session.own_words(text)

    def understood(text: str) -> bool:
        """Asked by the thread that listens; the rules live on the event loop."""
        if session.loop is None:
            return True
        try:
            return asyncio.run_coroutine_threadsafe(app.agent.knows(text), session.loop).result(1)
        except (TimeoutError, RuntimeError):  # busy, or about to stop: then it is as it is
            return True

    hindi, quick = HindiEar(settings.models_dir), QuickEar(settings.models_dir)
    stt = Transcriber(
        cfg,
        settings.models_dir,
        people=app.services.names,  # Whisper runs here, so they stay here
        words=settings.dictation.words,
        fixed=known,
        heard=app_names(settings.apps.sounds_like),
        hindi=hindi,
        quick=quick,
        understood=understood,
    )
    app.services.hindi, app.services.quick_ear = hindi, quick
    wake = wake_detector(settings) if wake_enabled else None
    voice = KnownVoice(settings.data_dir / "voice", settings.models_dir)
    session = VoiceSession(
        agent=app.agent,
        bus=app.bus,
        settings=settings,
        mic=MicStream(cfg.input_device),
        stt=stt,
        tts=app.services.tts,
        cues=Earcons(AudioPlayer(), enabled=cfg.earcons),
        wake=wake,
        vad=SpeechDetector(),
        dictation=(
            Inserter(settings.dictation, settings.safety) if settings.dictation.enabled else None
        ),
        other_mic=ClaudeMic(settings.claude),
        is_locked=session_locked,
        on_locked=lambda locked: _on_locked(app, locked),
        is_instant=app.agent.is_instant,
        show_dictation=settings.notch.enabled,
        addressee=Addressee(
            app.agent.is_command,
            # Never a cloud model: this can be other people talking.
            getattr(app.services.local_model, "chance_of_yes", None),
            follow_up_s=cfg.follow_up_s,
        ),
        hands_free=cfg.hands_free,
        pc_plays=pc_plays,
        voice=voice,
        talk_over=(
            TalkOver(SpeechMic(cfg.input_device), SpeechDetector()) if cfg.talk_over else None
        ),
        head_start=HeadStart(app.agent) if cfg.head_start else None,
    )
    app.services.set_hands_free = session.set_hands_free
    app.services.my_voice = MyVoice(
        session,
        voice,
        app.bus.publish,
        teach_wake_word=None if wake is None else lambda said: _teach(settings, wake, voice, said),
        aloud=not settings.notch.enabled,
    )
    notes = create_notetaker(settings, app, session, stt)
    app.services.notetaker = notes
    session.attach_notes(notes)
    return session


def _teach(
    settings: Settings, wake: WakeWordDetector, voice: KnownVoice, said: Sequence[Audio]
) -> None:
    """Blocking, some seconds. The wake word learns from the five sentences, and from recordings
    of `jarvis voice --train-wake` when they are of the same person."""
    began = time.perf_counter()
    called, other = wake_training.from_sentences(said)
    folder = wake_training.training_dir(settings.data_dir)
    detector = SpeechDetector()
    for clip in wake_training.load_wavs(folder / "positive"):
        detector.reset()
        frames = [clip[i : i + FRAME_SAMPLES] for i in range(0, len(clip), FRAME_SAMPLES)][:-1]
        if voice.check(spoken(frames, [detector.probability(frame) for frame in frames])).you:
            called.append(clip)
    other += wake_training.load_wavs(folder / "negative")
    better = wake_training.train_or_keep(
        settings.models_dir, settings.voice.wake_word, called, other
    )
    if better:
        wake.reload()
    log.info(
        "Wake word: %s from %d recordings in %.0f s",
        "learned your voice" if better else "stays as it was, nothing better came",
        len(called),
        time.perf_counter() - began,
    )


async def pc_plays() -> bool:
    """Whether sound comes out of the PC right now: a film, a song, or a call."""
    return await run_com(volume.output_peak) > PLAYING_PEAK


def _on_locked(app: App, locked: bool) -> None:
    app.services.quiet_speech = locked
    if app.services.notetaker is not None:
        app.services.notetaker.paused = locked


def create_notetaker(
    settings: Settings, app: App, session: VoiceSession, stt: Transcriber
) -> NoteTaker:
    """The notetaker shares the session's microphone and Whisper (ADR-118)."""

    async def summarize(lines: list[Line]) -> Notes | None:
        model = app.services.local_model  # never a cloud one: these are other people's words
        return None if model is None else await write_notes(model, lines)

    async def save_memo(text: str) -> None:
        folder = expand_folder(settings.notes.folder)
        await asyncio.to_thread(write_note, folder, datetime.now(), text)

    notes = NoteTaker(
        settings.notes,
        stt,
        app.bus,
        folder=lambda: meetings_folder(settings.notes.folder),
        summarize=summarize,
        save_memo=save_memo,
        say=session.announce,
        detector=SpeechDetector,
        system_audio=SystemAudio,
    )
    notes.on_change = session.notes_changed
    notes.is_jarvis_talking = lambda: session.state is VoiceState.SPEAKING
    return notes


async def prepare(session: VoiceSession, settings: Settings) -> None:
    """What the first key press needs, and nothing else: a fraction of a second (ADR-120).

    Raises ValueError first when the configured microphone is not there (at login it can show up
    late; `jarvis serve` then tries again).
    """
    await asyncio.to_thread(resolve_input_device, settings.voice.input_device)
    await session.load_detector()


async def load_models(session: VoiceSession, settings: Settings, console: Console) -> None:
    """The rest, while Jarvis already listens for its keys: Whisper, the voice, the wake word.
    Then a look at whether the microphone hears anything at all."""
    started = time.perf_counter()
    await session.load()
    took = time.perf_counter() - started
    log.info("Speech models ready in %.1f s", took)
    console.print(f"[dim]Speech models ready in {took:.1f}s[/dim]")
    if session.state is VoiceState.IDLE:
        await _check_microphone(settings, console)


def _report_loading(console: Console) -> Callable[[asyncio.Task[None]], None]:
    def done(task: asyncio.Task[None]) -> None:
        if not task.cancelled() and task.exception() is not None:
            log.error("Speech models could not load", exc_info=task.exception())
            console.print(f"[red]Speech could not load: {escape(str(task.exception()))}[/red]")

    return done


def start_hotkeys(
    settings: Settings,
    session: VoiceSession,
    loop: asyncio.AbstractEventLoop,
    console: Console,
) -> HotkeyListener:
    """Register the hotkeys system wide; events reach the session on its loop."""
    bindings = hotkey_bindings(settings)

    def on_hotkey(name: str, phase: str) -> None:  # runs on the hotkey thread
        loop.call_soon_threadsafe(session.on_hotkey, name, phase, time.monotonic())

    hotkeys = HotkeyListener(bindings, on_hotkey, hold={"ptt", "dictate"})
    hotkeys.start()
    for name in hotkeys.failed:
        console.print(
            f"[yellow]Could not register {escape(bindings[name].text)} "
            f"({name}); another app may own it. Change it in config/local.toml "
            f"under \\[{SECTIONS.get(name, 'voice')}].[/yellow]"
        )
    return hotkeys


def _print_banner(console: Console, settings: Settings, wake_enabled: bool) -> None:
    cfg = settings.voice
    lines = [
        f"[bold]Hold {escape(cfg.ptt_hotkey)}[/bold], speak after the beep, then release.",
        f'[bold]{escape(cfg.stop_hotkey)}[/bold] or saying "stop" cancels what Jarvis is doing.',
    ]
    if wake_enabled:
        lines.insert(1, 'Or say [bold]"Hey Jarvis"[/bold], wait for the beep, and speak.')
    if cfg.hands_free:
        lines.append('Hands-free is on: just say it. "Stop listening" ends it.')
    if settings.dictation.enabled:
        lines.append(
            f"[bold]Hold {escape(settings.dictation.hotkey)}[/bold] to dictate into any app."
        )
    if settings.notes.hotkey:
        lines.append(f"[bold]Press {escape(settings.notes.hotkey)}[/bold] to take notes.")
    lines.append("Tap a hold key instead of holding it to keep your hands free.")
    lines.append("Confirmations: say yes or no, or press y or n here. Ctrl+C quits.")
    console.print("\n".join(lines))


def setup_voice(settings: Settings, console: Console) -> int:
    cfg = settings.voice
    with console.status("Downloading speech-to-text model..."):
        Transcriber(cfg, settings.models_dir).load()
    with console.status("Downloading Piper voice..."):
        try:
            ensure_piper_voice(settings.models_dir, settings.tts.piper_voice)
        except ImportError:
            console.print("[yellow]Piper is not installed; the SAPI voice will be used.[/yellow]")
    with console.status("Downloading wake word and VAD models..."):
        ensure_wake_models(settings.models_dir, cfg.wake_word)
    console.print(f"Voice models are ready in {escape(str(settings.models_dir))}")
    return 0


def wake_test(settings: Settings, console: Console, *, seconds: float) -> int:
    """Print the microphone level and the wake word score twice a second, nothing else.

    Nothing is recorded or transcribed. Use it to check that "Hey Jarvis" scores above
    wake_threshold from where you sit, and to pick a threshold for config/local.toml.
    """
    cfg = settings.voice
    detector = wake_detector(settings)
    with console.status("Loading the wake word model..."):
        detector.load()
    trained = " with the verifier trained on your voice" if detector.verified else ""
    console.print(
        f'Say "Hey Jarvis" a few times{trained}. Threshold {cfg.wake_threshold:.2f} '
        f"(wake_threshold under \\[voice]). "
        f"Microphone: {escape(str(cfg.input_device or 'default'))}."
    )

    async def measure() -> int:
        mic = MicStream(cfg.input_device)
        await mic.start()
        hits = 0
        try:
            end = time.monotonic() + seconds
            window: list[float] = []
            levels: list[float] = []
            peaks: list[float] = []  # the best score of each half second
            loudness: list[float] = []  # the loudest frame of each half second
            while time.monotonic() < end:
                frame = await asyncio.wait_for(mic.read(), timeout=3)
                if frame is None:
                    break
                window.append(await asyncio.to_thread(detector.score, frame))
                levels.append(rms(frame))
                if len(window) == 6:  # about half a second
                    best, level = max(window), max(levels)
                    peaks.append(best)
                    loudness.append(level)
                    bar = "#" * min(40, int(level / 50))
                    mark = "  [bold green]WAKE[/bold green]" if best >= cfg.wake_threshold else ""
                    console.print(f"level {level:6.0f} {bar:<40} score {best:.2f}{mark}")
                    if best >= cfg.wake_threshold:
                        hits += 1
                        detector.reset()
                    window, levels = [], []
        except TimeoutError:
            console.print("[red]The microphone sent no audio for 3 seconds.[/red]")
            return 1
        finally:
            await mic.stop()
        console.print(f"{hits} wake word detection(s) in {seconds:.0f} s.")
        console.print(wake_advice(peaks, loudness, cfg.wake_threshold, detector.verified))
        return 0

    return asyncio.run(measure())


SPEAKING_LEVEL = 300  # a half second this loud is speech
QUIET_LEVEL = 150  # and one this quiet is a pause between tries


def count_tries(loudness: list[float]) -> int:
    """How many times you spoke: a loud half second right after a quiet one."""
    tries, quiet = 0, True
    for level in loudness:
        if level >= SPEAKING_LEVEL and quiet:
            tries += 1
        quiet = level < QUIET_LEVEL if level < SPEAKING_LEVEL else False
    return tries


def wake_advice(peaks: list[float], loudness: list[float], threshold: float, verified: bool) -> str:
    """What to do after a wake test: how many tries were caught, and the fix for the rest."""
    if not peaks or max(peaks) < 0.1:
        return "The wake word never registered: check the microphone (level) and say it clearly."
    hits = sum(p >= threshold for p in peaks)
    tries = max(count_tries(loudness), hits)
    misses = sorted((p for p in peaks if threshold * 0.4 <= p < threshold), reverse=True)
    caught = f"Caught {hits} of about {tries} tries."
    if hits >= max(1, round(tries * 0.8)):
        return f"{caught} It works. If it wakes up on its own, raise wake_threshold a little."
    near = ", ".join(f"{p:.2f}" for p in misses[:5]) or "much less"
    if verified:
        return (
            f"{caught} The misses scored {near}, below {threshold:.2f}. Train again in your usual "
            "spot (uv run jarvis voice --train-wake)."
        )
    tip = (
        f"{caught} The misses scored {near}, just below the threshold {threshold:.2f}. The fix: "
        "teach it your voice (about two minutes): uv run jarvis voice --train-wake"
    )
    if misses:
        stopgap = max(0.2, round(misses[0] * 0.8, 2))
        tip += f". A quick stopgap: wake_threshold = {stopgap} under [voice]"
    return tip + "."


WAKE_CLIP_MIN_RMS = 150  # below this a clip is mostly silence


def train_wake(settings: Settings, console: Console) -> int:
    """Record your voice and train the wake word verifier (ADR-064)."""
    import sounddevice as sd

    training = wake_training
    cfg = settings.voice
    index = resolve_input_device(cfg.input_device)
    folder = training.training_dir(settings.data_dir)

    frames: list[np.ndarray] = []

    def record(seconds: float) -> np.ndarray:
        """From the stream that stays open: a freshly opened microphone sends silence for about
        half a second, which cut the "Hey" off every clip."""
        frames.clear()
        time.sleep(seconds)
        audio = np.concatenate(frames)[:, 0] if frames else np.zeros(0, dtype=np.int16)
        return audio[: int(seconds * 16_000)]

    console.print(
        'Jarvis will learn your voice from 8 recordings of "Hey Jarvis" and about 25 seconds '
        f"of other speech. They stay in {escape(str(folder))}. Sit where you usually sit."
    )
    stream = sd.InputStream(
        samplerate=16_000,
        channels=1,
        dtype="int16",
        device=index,
        callback=lambda data, *_: frames.append(data.copy()),
    )
    positives: list[np.ndarray] = []
    with stream:
        time.sleep(0.6)  # let the microphone settle before the first clip
        while len(positives) < 8:
            number = len(positives) + 1
            input(f'[{number}/8] Press Enter, then say "Hey Jarvis" once (2 seconds)... ')
            clip = record(2.0)
            level = int(np.sqrt(np.mean(clip.astype(np.float64) ** 2))) if len(clip) else 0
            if level < WAKE_CLIP_MIN_RMS:
                console.print(f"  [yellow]That was very quiet (level {level}); once more.[/yellow]")
                continue
            console.print(f"  [green]Got it[/green] (level {level}).")
            positives.append(clip)
            training.save_wav(folder / "positive" / f"{number:02d}.wav", clip)
        console.print(
            "\nNow read this aloud at a normal pace (20 seconds):\n\n"
            f"  {training.NEGATIVE_PASSAGE}\n"
        )
        input("Press Enter and start reading... ")
        speech = record(20.0)
        input("Now press Enter and stay quiet for 5 seconds (the room's own noise)... ")
        quiet = record(5.0)
    negatives = training.split(speech) + training.split(quiet)
    for number, clip in enumerate(negatives, start=1):
        training.save_wav(folder / "negative" / f"{number:02d}.wav", clip)

    with console.status("Training on your voice..."):
        try:
            report = training.train(settings.models_dir, cfg.wake_word, positives, negatives)
        except ValueError as exc:
            console.print(f"[red]{escape(str(exc))}[/red]")
            return 1
    scores = ", ".join(f"{s:.2f}" for s in report.positive_scores)
    console.print(
        f'Trained on {report.positive_examples} moments of your "Hey Jarvis" and '
        f"{report.negative_examples} of other sound.\nYour recordings now score: {scores} "
        f"({report.caught} of 8 above 0.50). Other speech peaks at {report.negative_best:.2f}."
    )
    if report.negative_best >= cfg.wake_threshold:
        console.print(
            "[yellow]Other speech also scores high: it may wake up on its own. Train again with "
            'clearer "Hey Jarvis" recordings.[/yellow]'
        )
    console.print("Check it live: uv run jarvis voice --wake-test 30")
    return 0


def list_devices(console: Console) -> int:
    for index, name, is_default in list_input_devices():
        marker = "  [green](Windows default)[/green]" if is_default else ""
        console.print(f"{index:>3}  {escape(name)}{marker}")
    console.print(
        "[dim]To pick one, set input_device under \\[voice] in config/local.toml to part of its "
        'name, for example input_device = "Microphone Array".[/dim]'
    )
    return 0


async def _check_microphone(settings: Settings, console: Console) -> None:
    device = settings.voice.input_device
    try:
        level = await microphone_level(device)
    except Exception as exc:
        console.print(f"[red]Could not open the microphone: {escape(str(exc))}[/red]")
        return
    if level < SILENT_RMS:
        name = escape(str(device or "the Windows default microphone"))
        console.print(
            f"[yellow]{name} is sending pure silence (muted, or a virtual device). "
            "Run `uv run jarvis voice --list-devices` and set input_device under \\[voice] "
            "in config/local.toml.[/yellow]"
        )
