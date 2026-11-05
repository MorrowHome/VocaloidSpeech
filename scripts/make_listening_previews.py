"""Fixed linear gain for listening; the native WAV/PCM and evidence stay intact."""

from array import array
import hashlib
import json
import math
from pathlib import Path
import wave

ROOT = Path(__file__).resolve().parents[1]


def main():
    directory = ROOT / "outputs/phase2"
    summary = json.loads((directory / "summary.json").read_text(encoding="utf-8"))
    previews = []
    for result in summary["samples"]:
        if result["voice"] != "v4-meng":
            continue
        source = Path(result["wav"])
        destination = source.with_name(source.stem + ".listen.wav")
        if destination.exists():
            raise FileExistsError(destination)
        with wave.open(str(source), "rb") as wav:
            params = wav.getparams()
            samples = array("h", wav.readframes(wav.getnframes()))
        peak = max(abs(v) for v in samples)
        gain = (32767 * 10 ** (-3 / 20)) / peak
        scaled = array("h", (round(v * gain) for v in samples))
        with wave.open(str(destination), "wb") as wav:
            wav.setparams(params)
            wav.writeframes(scaled.tobytes())
        if len(scaled) != len(samples) or max(abs(v) for v in scaled) > 32767:
            raise RuntimeError("Preview gain changed length or caused clipping")
        previews.append({"source": str(source), "preview": str(destination), "gain_db": 20 * math.log10(gain),
            "processing": "one constant gain; no denoising, pitch/formant change or resynthesis",
            "sha256": hashlib.sha256(destination.read_bytes()).hexdigest()})
        print(json.dumps({"preview": str(destination), "gain_db": round(20 * math.log10(gain), 2)}, ensure_ascii=True))
    (directory / "listening-previews.json").write_text(json.dumps(previews, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
