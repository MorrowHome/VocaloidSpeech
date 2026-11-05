"""Validate actual PCM16 samples, independent of the engine's success return value."""

from array import array
import hashlib
import io
import math
from pathlib import Path
import sys
import wave


def inspect_pcm16(path: Path | bytes, pcm_output: Path | None = None):
    audio = path if isinstance(path, bytes) else path.read_bytes()
    with wave.open(io.BytesIO(audio), "rb") as wav:
        if wav.getsampwidth() != 2 or wav.getcomptype() != "NONE":
            raise ValueError("Expected uncompressed PCM16 WAV")
        rate, channels, frames = wav.getframerate(), wav.getnchannels(), wav.getnframes()
        if rate != 44100 or channels != 1 or frames < rate // 10:
            raise ValueError("Expected at least 100 ms of 44.1 kHz mono PCM")
        pcm = wav.readframes(frames)
        if len(pcm) != frames * channels * 2:
            raise ValueError("WAV sample data is truncated")
    samples = array("h", pcm)
    if sys.byteorder != "little":
        samples.byteswap()
    peak = max((abs(v) for v in samples), default=0)
    nonzero = sum(v != 0 for v in samples)
    rms = math.sqrt(sum(v * v for v in samples) / len(samples)) / 32768
    if peak < 33 or rms < 0.00001 or nonzero / len(samples) < 0.005:
        raise ValueError("PCM is silent or below the proof threshold; synthesis not proven")
    if pcm_output:
        pcm_output.parent.mkdir(parents=True, exist_ok=True)
        pcm_output.write_bytes(pcm)
    return {
        "sample_rate": rate, "channels": channels, "sample_format": "s16le",
        "frames": frames, "duration_seconds": frames / rate,
        "peak_pcm16": peak, "peak_dbfs": 20 * math.log10(peak / 32768),
        "rms_dbfs": 20 * math.log10(rms), "nonzero_samples": nonzero,
        "clipped_samples": sum(v in (-32768, 32767) for v in samples),
        "wav_sha256": hashlib.sha256(audio).hexdigest(),
        "pcm_sha256": hashlib.sha256(pcm).hexdigest(), "pcm_bytes": len(pcm),
    }
