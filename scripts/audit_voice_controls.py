"""Controlled real-audio comparison of individual voice parameters."""

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from narration_engine import NarrationEngine
from mandarin_prosody import SpeechOptions
from audio_evidence import inspect_pcm16


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--with-pitch-shift", action="store_true")
    args = parser.parse_args()
    output = args.out.resolve()
    output.mkdir(parents=True, exist_ok=False)
    clips = output / "clips"
    clips.mkdir()
    cases = [("01_基准", {}), ("02_重复基准", {}), ("03_力度最小", {"energy": .4}),
        ("04_力度最大", {"energy": 1.8}), ("05_气声最大", {"breath": 100}),
        ("06_颤音最大", {"vibrato": 100}), ("07_起伏最小", {"tone_strength": .3}),
        ("08_起伏最大", {"tone_strength": 2})]
    if args.with_pitch_shift:
        cases.extend([("09_整体降低五半音", {"pitch_shift": -5}), ("10_整体升高五半音", {"pitch_shift": 5})])
        cases.extend([("11_柔和预设", {"style": "soft"}), ("12_播报预设", {"style": "news"}),
            ("13_强调预设", {"style": "drama"})])
    results = []
    with (output / "native.jsonl").open("x", encoding="utf-8") as log_file:
        def log(event, **fields):
            log_file.write(json.dumps({"event": event, **fields}, ensure_ascii=False) + "\n")
            log_file.flush()
        with NarrationEngine(Path(r"D:\POCALOID5ESV\Editor"),
                Path(r"C:\Program Files\Common Files\VOCALOID6\Explib"), None, log) as narrator:
            for title, values in cases:
                options = {"style": "read", "breath": 0, "vibrato": 0, **values} if "style" not in values else values
                result = narrator.render("妈妈说，今天的天气真好。", "BK8H76TAEHXWSKDB", SpeechOptions(),
                    clips / (title + ".wav"), keep_debug=True, reference_options=options)
                stats = inspect_pcm16(Path(result["file"]))
                results.append({"title": title, **result, "rms_dbfs": stats["rms_dbfs"]})
                print(json.dumps({"case": title, "seconds": stats["duration_seconds"],
                    "rms_dbfs": stats["rms_dbfs"], "gain_db": result["gain_db"]}, ensure_ascii=False), flush=True)
    (output / "samples.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
