"""Make a fixed-gain, RMS-matched comparison; never alter native originals."""

from array import array
import hashlib
import json
import math
from pathlib import Path
import wave

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs/quality-fix"


def main():
    sources = [
        ("00_previous", ROOT / "outputs/phase2/02_v4_meng_daily.wav"),
        ("01_layout_fix", OUT / "01_v4_meng_layout_fix.wav"),
        ("02_reference_rules", OUT / "02b_v4_meng_reference_rules.wav"),
    ]
    results = []
    for name, source in sources:
        target = OUT / (name + ".listen.wav")
        if target.exists():
            raise FileExistsError(target)
        with wave.open(str(source), "rb") as wav:
            params = wav.getparams()
            pcm = array("h", wav.readframes(wav.getnframes()))
        rms = math.sqrt(sum(v * v for v in pcm) / len(pcm))
        gain = min(32768 * 10 ** (-24 / 20) / rms, 32767 * 10 ** (-1 / 20) / max(abs(v) for v in pcm))
        scaled = array("h", (round(v * gain) for v in pcm))
        with wave.open(str(target), "wb") as wav:
            wav.setparams(params)
            wav.writeframes(scaled.tobytes())
        results.append({"name": name, "source": str(source), "preview": str(target),
            "gain_db": 20 * math.log10(gain), "target_rms_dbfs": -24,
            "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
            "preview_sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
            "processing": "constant gain only, RMS-matched, no pitch/formant/time change"})
        print(str(target))
    (OUT / "comparison.json").write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
