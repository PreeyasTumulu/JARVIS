"""What each speech model makes of spoken commands. Writes one JSON line per clip and model.

real:   people who read commands aloud ("Timers and Such", CC0), test and dev speakers
voices: my own list of everyday commands, read by computer voices trained on Indian speakers of
        English (L2-ARCTIC: CC BY-NC, only for this measurement; VCTK: CC BY) and a few others
"""
import argparse, csv, io, json, random, time, wave, zipfile
from pathlib import Path

import numpy as np

from jarvis.config import VoiceSettings, load_settings
from jarvis.core.everyday import fixed_phrase
from jarvis.voice.heard import app_names
from jarvis.voice.phrases import clean_transcript
from jarvis.voice.quick_ear import QuickEar
from jarvis.voice.stt import Transcriber
from zipls import Far

RATE = 16_000
HERE = Path(__file__).parent
# (voice, speaker): Hindi speakers of L2-ARCTIC, Indian speakers of VCTK, and two others
VOICES = [("en_US-l2arctic-medium", s) for s in ("ASI", "RRBI", "SVBI", "TNI")] + [
    ("en_GB-vctk-medium", s) for s in ("p248", "p251", "p376")] + [
    ("en_US-lessac-medium", None), ("en_GB-alan-medium", None)]


def resampled(x, rate):
    if rate == RATE:
        return x.astype(np.int16)
    at = np.arange(int(len(x) * RATE / rate)) * rate / RATE
    if rate > RATE:  # a plain low pass first
        k = int(round(rate / RATE)) | 1
        x = np.convolve(x.astype(np.float64), np.hanning(k + 2)[1:-1] / np.hanning(k + 2)[1:-1].sum(), "same")
    return np.interp(at, np.arange(len(x)), x).astype(np.int16)


def real(part, of):
    far = Far("https://zenodo.org/api/records/4623772/files/timers-and-such-v1.0.zip/content")
    z = zipfile.ZipFile(io.BufferedReader(far, 1 << 20))
    rows = []
    for name in ("test-real.csv", "dev-real.csv"):
        rows += list(csv.DictReader(io.StringIO(z.read(name).decode("utf-8"))))
    for i, row in enumerate(rows):
        if i % of != part:
            continue
        for _ in range(4):
            try:
                raw = z.read(row["path"]); break
            except Exception as exc:
                print("again", row["path"], exc); time.sleep(3)
        else:
            continue
        with wave.open(io.BytesIO(raw)) as w:
            x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
            if w.getnchannels() > 1:
                x = x[:: w.getnchannels()]
            x = resampled(x, w.getframerate())
        yield {"id": row["path"], "who": row["speakerId"][:8], "said": row["transcription"], "meant": row["semantics"], "kind": "real"}, x


def voices(part, of):
    from piper import PiperVoice, SynthesisConfig
    from piper.download_voices import download_voice
    folder = Path("models/piper"); folder.mkdir(parents=True, exist_ok=True)
    loaded = {}
    for name in {v for v, _ in VOICES}:
        download_voice(name, folder)
        loaded[name] = (PiperVoice.load(str(folder / f"{name}.onnx")), json.loads((folder / f"{name}.onnx.json").read_text("utf-8")).get("speaker_id_map", {}))
    said = [s for s in (HERE / "everyday.txt").read_text("utf-8").splitlines() if s.strip() and not s.startswith(("@", "#"))]
    rng = np.random.default_rng(7)
    def speak(text, voice, who):
        v, ids = loaded[voice]
        cfg = SynthesisConfig(speaker_id=ids[who]) if who else SynthesisConfig()
        x = np.concatenate([np.frombuffer(c.audio_int16_bytes, dtype=np.int16) for c in v.synthesize(text, cfg)])
        x = resampled(x, v.config.sample_rate).astype(np.float64)
        pad = np.zeros(RATE // 4)
        return np.concatenate([pad, x, pad])
    babble = [speak(said[i * 37 % len(said)], *VOICES[i % len(VOICES)]) for i in range(24)]
    bed = np.zeros(RATE * 40)
    for i, b in enumerate(babble):
        at = int(rng.integers(0, len(bed) - len(b))); bed[at:at + len(b)] += b / (np.sqrt(np.mean(b ** 2)) + 1)
    bed /= np.sqrt(np.mean(bed ** 2))
    for i, text in enumerate(said):
        if i % of != part:
            continue
        voice = VOICES[(i // of) % len(VOICES)]
        x = speak(text, *voice); level = np.sqrt(np.mean(x[x != 0] ** 2))
        at = int(rng.integers(0, len(bed) - len(x)))
        who = voice[1] or voice[0][6:-7]
        hiss = rng.normal(0, level / 10 ** (25 / 20), len(x))
        yield {"id": f"{i}", "who": who, "said": text, "meant": None, "kind": "quiet"}, np.clip(x + hiss, -32767, 32767).astype(np.int16)
        talk = bed[at:at + len(x)] * level / 10 ** (10 / 20)
        yield {"id": f"{i}", "who": who, "said": text, "meant": None, "kind": "people talking"}, np.clip(x + talk, -32767, 32767).astype(np.int16)


def names(part, of):
    import benchmark_names as names
    from piper import PiperVoice, SynthesisConfig
    from piper.download_voices import download_voice
    folder = Path("models/piper"); folder.mkdir(parents=True, exist_ok=True)
    loaded = {}
    for v, _ in VOICES[:7]:
        if v not in loaded:
            download_voice(v, folder)
            loaded[v] = (PiperVoice.load(str(folder / f"{v}.onnx")), json.loads((folder / f"{v}.onnx.json").read_text("utf-8")).get("speaker_id_map", {}))
    rng = np.random.default_rng(3); i = 0
    for n, name in enumerate(names.SPOKEN):
        for w, (v, who) in enumerate(VOICES[:7]):
            i += 1
            if i % of != part:
                continue
            voice, ids = loaded[v]; text = names.SAY[(n + w) % 2].format(name)
            x = np.concatenate([np.frombuffer(c.audio_int16_bytes, dtype=np.int16) for c in voice.synthesize(text, SynthesisConfig(speaker_id=ids[who]))])
            x = resampled(x, voice.config.sample_rate).astype(np.float64); pad = np.zeros(RATE // 4); x = np.concatenate([pad, x, pad])
            x += rng.normal(0, np.sqrt(np.mean(x ** 2)) / 18, len(x))
            yield {"id": f"{i}", "who": who, "said": text, "meant": name, "kind": "names"}, np.clip(x, -32767, 32767).astype(np.int16)


def read(part, of, folder, kind, most):
    """Recordings with their texts, from `folder`: NPTEL (wav and txt beside each other) or LibriSpeech (flac)."""
    import av
    rows = []
    for p in sorted(Path(folder).rglob("*.trans.txt")):
        for line in p.read_text("utf-8").splitlines():
            key, _, said = line.partition(" "); rows.append((p.parent / f"{key}.flac", said.lower()))
    if not rows:
        texts = {p.stem: p for p in Path(folder).rglob("*.txt")}
        rows = [(p, texts[p.stem].read_text("utf-8").strip()) for p in sorted(Path(folder).rglob("*.wav")) if p.stem in texts]
    print(kind, len(rows), "recordings", rows[:1])
    random.Random(5).shuffle(rows)
    for i, (path, said) in enumerate(rows[:most]):
        if i % of != part:
            continue
        with av.open(str(path)) as box:
            again = av.AudioResampler(format="s16", layout="mono", rate=RATE)
            x = np.concatenate([f.to_ndarray().ravel() for frame in box.decode(audio=0) for f in again.resample(frame)])
        if len(x) < 28 * RATE:
            yield {"id": path.stem, "who": path.stem[:8], "said": said, "meant": None, "kind": kind}, x.astype(np.int16)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("source", choices=("real", "voices", "names", "nptel", "libri")); p.add_argument("--part", default="1/1"); p.add_argument("--out", type=Path, required=True)
    p.add_argument("--models", default="jarvis,quick")
    a = p.parse_args(); n, of = map(int, a.part.split("/"))
    heard = app_names(load_settings(Path("config"), include_local=False, env_file=Path("none.env")).apps.sounds_like)
    make = {"real": real, "voices": voices, "names": names, "nptel": lambda n, k: read(n, k, "rec/nptel", "nptel", 320), "libri": lambda n, k: read(n, k, "rec/libri", "libri", 240)}
    clips = list(make[a.source](n - 1, of)); dictation = a.source in ("nptel", "libri"); people = None
    if a.source == "names":
        import benchmark_names as bn
        called = bn.chat_list(184); people = bn.book_with(list(called.values()))
    print(len(clips), "clips", sum(len(x) for _, x in clips) / RATE / max(1, len(clips)), "s each")
    import psutil
    me = psutil.Process()
    with a.out.open("w", encoding="utf-8") as out:
        for model in a.models.split(","):
            began = time.perf_counter(); before = me.memory_info().rss
            ear = QuickEar(Path("models"), threads=4) if model == "quick" else None
            if ear: ear.fetch()
            stt = Transcriber(VoiceSettings(stt_device="cpu", stt_cpu_threads=4), Path("models"), fixed=fixed_phrase, heard=heard, people=people, quick=ear)
            stt.load(); sure = [0.0]
            if ear:
                real_hear = ear.hear
                def keep(x):
                    text, sure[0] = real_hear(x); return text, sure[0]
                ear.hear = keep
                if dictation: stt._quickly_dictate = True
            stt.transcribe(clips[0][1], dictation=dictation); print(f"::notice::{model} ready in {time.perf_counter() - began:.1f} s, {(me.memory_info().rss - before) / 1e6:.0f} MB")
            for info, x in clips:
                t = time.perf_counter()
                try:
                    text = ear.hear(x)[0] if ear and dictation else stt.transcribe(x, dictation=dictation).text
                except Exception as exc:
                    text = ""; print(f"::warning::{model}: {exc!r}"[:600])
                ms = 1000 * (time.perf_counter() - t)
                end = bn.outcome(people, text, called[info["meant"]]) if people else ""
                out.write(json.dumps({**info, "model": model, "heard": text, "ms": round(ms), "s": round(len(x) / RATE, 2), "sure": round(sure[0], 3), "end": end}, ensure_ascii=False) + "\n")
            out.flush(); print(model, "done after", round(time.perf_counter() - began), "s")


if __name__ == "__main__": main()
