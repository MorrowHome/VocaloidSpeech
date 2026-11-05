"""Independent offline Mandarin ASR check; not a naturalness/emotion score."""

import argparse
import json
from pathlib import Path
import re
import sys
import wave

import numpy as np
from pypinyin import lazy_pinyin, Style
import sherpa_onnx

ROOT = Path(__file__).resolve().parents[1]


def edit_distance(a, b):
    previous = list(range(len(b) + 1))
    for i, left in enumerate(a, 1):
        current = [i]
        for j, right in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (left != right)))
        previous = current
    return previous[-1]


def normalize(text):
    return "".join(re.findall(r"[\u3400-\u9fffA-Za-z0-9]", text)).lower()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    model = ROOT / ".research/route-review/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17"
    recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(model=str(model / "model.int8.onnx"),
        tokens=str(model / "tokens.txt"), num_threads=2, language="zh", use_itn=False)
    report = json.loads(args.report.read_text(encoding="utf-8"))
    old = json.loads((ROOT / "outputs/fastspeech2-direct-v1/samples.json").read_text(encoding="utf-8"))
    cases = []
    for row in report["samples"]:
        before = next(r for r in old["samples"] if r["case"] == row["case"])
        cases.extend([(row["case"], "A_current", row["text"], row["baseline_file"]),
            (row["case"], "B_rejected", row["text"], before["B_fastspeech2"]["file"])])
        cases.extend((row["case"], m["onset"], row["text"], m["file"]) for m in row["modes"])
    results = []
    for label, mode, expected, filename in cases:
        with wave.open(filename, "rb") as wav:
            assert wav.getsampwidth() == 2 and wav.getnchannels() == 1
            rate = wav.getframerate()
            samples = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2").astype(np.float32) / 32768
        stream = recognizer.create_stream()
        stream.accept_waveform(rate, samples)
        recognizer.decode_stream(stream)
        recognized = stream.result.text
        a, b = normalize(expected), normalize(recognized)
        expected_py = lazy_pinyin(a, style=Style.TONE3, neutral_tone_with_five=True)
        recognized_py = lazy_pinyin(b, style=Style.TONE3, neutral_tone_with_five=True)
        row = {"case": label, "mode": mode, "expected": expected, "recognized": recognized,
            "character_error_rate": edit_distance(a, b) / max(1, len(a)),
            "pinyin_tone_error_rate": edit_distance(expected_py, recognized_py) / max(1, len(expected_py))}
        results.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)
    result = {"model": model.name, "hotwords_or_expected_text_prompt": False,
        "purpose": "independent transcription check; not subjective quality or emotional expressiveness",
        "samples": results}
    (args.report.parent / "intelligibility.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
