"""Whether each ear writes the name "Jarvis" so that hands-free listening knows it is meant."""
import collections, sys
from pathlib import Path
import numpy as np
sys.path.insert(0, "measure")
from hear import RATE, VOICES, resampled
from jarvis.config import VoiceSettings
from jarvis.voice.phrases import is_named
from jarvis.voice.quick_ear import QuickEar
from jarvis.voice.stt import Transcriber
from piper import PiperVoice, SynthesisConfig
from piper.download_voices import download_voice
import json

SAID = ["Jarvis, open notepad.", "Jarvis, what's the weather tomorrow?", "Hey Jarvis, set a timer for ten minutes.", "Jarvis, play some music.", "Jarvis, who is the prime minister of Japan?", "Okay Jarvis, mute the sound.",
        "Open notepad.", "What's the weather tomorrow?", "The service was good, and the food was fine."]
folder = Path("models/piper"); folder.mkdir(parents=True, exist_ok=True); loaded = {}
for name in {v for v, _ in VOICES}:
    download_voice(name, folder)
    loaded[name] = (PiperVoice.load(str(folder / f"{name}.onnx")), json.loads((folder / f"{name}.onnx.json").read_text("utf-8")).get("speaker_id_map", {}))
quick = QuickEar(Path("models"), threads=4); quick.fetch()
whisper = Transcriber(VoiceSettings(stt_device="cpu", stt_cpu_threads=4), Path("models")); whisper.load()
right, lines, rng = collections.Counter(), [], np.random.default_rng(1)
for text in SAID:
    for voice, who in VOICES:
        v, ids = loaded[voice]
        x = np.concatenate([np.frombuffer(c.audio_int16_bytes, dtype=np.int16) for c in v.synthesize(text, SynthesisConfig(speaker_id=ids[who]) if who else SynthesisConfig())])
        x = resampled(x, v.config.sample_rate).astype(np.float64); pad = np.zeros(RATE // 4); x = np.concatenate([pad, x, pad]); x += rng.normal(0, np.sqrt(np.mean(x ** 2)) / 18, len(x)); x = np.clip(x, -32767, 32767).astype(np.int16)
        q = quick.hear(x)[0]; w = whisper.transcribe(x)
        kind = "called" if "Jarvis" in text else "not called"; want = kind == "called"
        right[f"{kind}: quick"] += is_named(q) == want; right[f"{kind}: whisper"] += w.named == want; right[f"{kind}: of"] += 1
        if is_named(q) != want: lines.append(f"{who or voice}: {text} | {q}")
print("::notice title=called::" + "%0A".join([str(dict(right)), *lines])[:3900])
