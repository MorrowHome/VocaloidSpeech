"""Compare native preview cache with native WAV export from the same sequence."""

import io
import json
from pathlib import Path
import sys
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".venv/Lib/site-packages"))
sys.path.insert(0, str(ROOT / "src"))
import numpy as np
from native_engine import NativeEngine
from reference_synthesis import compose_reference, write_native_score


def pcm(audio):
    with wave.open(io.BytesIO(audio), "rb") as source:
        assert (source.getframerate(), source.getnchannels(), source.getsampwidth()) == (44100, 1, 2)
        return np.frombuffer(source.readframes(source.getnframes()), dtype="<i2").astype(float)


def main():
    output = ROOT / "outputs/preview-parity-audit"
    output.mkdir(parents=True, exist_ok=False)
    engine = NativeEngine(Path(r"D:\POCALOID5ESV\Editor"),
        Path(r"C:\Program Files\Common Files\VOCALOID6\Explib"), lambda *a, **kw: None)
    rows = []
    try:
        banks = engine.initialize()
        bank = next(b for b in banks if b["compID"] == "BK8H76TAEHXWSKDB")
        for style in ("read", "soft"):
            song, plan = compose_reference("妈妈说，今天的天气真好。", style)
            score = write_native_score(song, bank, output / (style + ".vsqx"), articulation="connected")
            target = output / (style + ".export.wav")
            try:
                engine.render_vsqx(bank["compID"], score, target, expression_policy="source")
                part = engine.part_at(engine.track_at(engine.sequence, 0), 0)
                cache_bytes = Path(engine.part_wave(part)).read_bytes()
                cache, exported = pcm(cache_bytes), pcm(target.read_bytes())
                n = 1 << (len(cache) + len(exported) - 1).bit_length()
                correlations = np.fft.irfft(np.fft.rfft(cache, n) * np.conj(np.fft.rfft(exported, n)), n)
                difference = len(cache) - len(exported)
                lag = int(np.argmax(correlations[:max(1, difference + 1)]))
                aligned = cache[lag:lag + len(exported)]
                scale = np.dot(aligned, exported) / np.dot(aligned, aligned)
                residual = np.linalg.norm(exported - aligned * scale) / np.linalg.norm(exported)
                row = {"style": style, "cache_frames": len(cache), "export_frames": len(exported),
                    "alignment_frames": lag, "alignment_ms": lag / 44.1,
                    "amplitude_scale": float(scale), "relative_residual": float(residual),
                    "correlation": float(np.corrcoef(aligned, exported)[0, 1])}
                rows.append(row)
                print(json.dumps(row), flush=True)
            finally:
                engine.release_sequence()
    finally:
        engine.close()
        (output / "comparison.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
