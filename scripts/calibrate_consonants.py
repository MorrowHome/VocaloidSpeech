"""Render real V4 Meng velocity controls and measure their audible attacks."""

import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from consonant_timing import audible_attack
from mandarin_phonemes import phonemes
from narration_engine import NarrationEngine
from native_engine import FixedScore
from prosody_transfer import pitch_track, read_pcm16
from pypinyin.contrib.tone_convert import to_initials

VELOCITIES = (32, 48, 64, 80, 96)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--reuse-audio", type=Path, help="Reanalyse an existing calibration WAV without rendering again")
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    syllables = set()
    for case in ("exclamation", "dialogue"):
        source = ROOT / f"outputs/mandarin-reference-fix-v1/debug/{case}.alignment.json"
        for group in json.loads(source.read_text(encoding="utf-8"))["groups"]:
            initial = to_initials(group["pinyin"], strict=True)
            if initial and initial not in ("m", "n", "l", "r"):
                syllables.add(group["pinyin"])
    notes, conditions = [], []
    for pinyin in sorted(syllables):
        for velocity in VELOCITIES:
            index = len(notes)
            start = round((.4 + index * .68) * 960)
            notes.append({"position": start, "duration": 307, "number": 63, "velocity": velocity,
                "lyric": pinyin, "phonemes": phonemes(pinyin), "expression": {"opening": 109}})
            conditions.append({"pinyin": pinyin, "velocity": velocity, "vowel_seconds": start / 960})
    controls = [{"position": 0, "controller": k, "value": v} for k, v in
        (("PBS", 12), ("PIT", 0), ("DYN", 64), ("BRE", 9), ("BRI", 78), ("CLE", 68), ("POR", 6))]
    score = {"notes": notes, "duration": notes[-1]["position"] + 600, "controls": controls, "speech_mode": True}
    (out / "score.json").write_text(json.dumps(score, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.reuse_audio:
        audio = args.reuse_audio.resolve()
        # Reuse only the score's known recording, not an arbitrary WAV with
        # the same duration. Historical v1 did not write a score hash.
        old = json.loads((audio.parent / "report.json").read_text(encoding="utf-8"))
        if [{k: r[k] for k in ("pinyin", "velocity", "vowel_seconds")} for r in old["rows"]] != conditions:
            raise ValueError("Reused calibration conditions differ")
        result = {"render_seconds": None}
    else:
        audio = out / "velocity_calibration.wav"
        with (out / "native.jsonl").open("x", encoding="utf-8") as stream:
            def log(event, **fields):
                stream.write(json.dumps({"event": event, **fields}, ensure_ascii=False) + "\n")
                stream.flush()
            with NarrationEngine(Path(r"D:\POCALOID5ESV\Editor"),
                    Path(r"C:\Program Files\Common Files\VOCALOID6\Explib"), None, log) as narrator:
                try:
                    result = narrator.engine.render_fixed("BK8H76TAEHXWSKDB", audio, FixedScore.from_dict(score))
                finally:
                    narrator.engine.release_sequence()
    samples, sr = read_pcm16(audio)
    track = pitch_track(samples, sr)
    rows = []
    for condition in conditions:
        t = condition["vowel_seconds"]
        measured = audible_attack(samples, sr, track, t, t - .30)
        rows.append({**condition, "measurement": measured})
    report = {"voice_id": "BK8H76TAEHXWSKDB", "engine_version": "6.1.0.1", "rows": rows,
        "velocities": VELOCITIES, "native_seconds": result["render_seconds"],
        "audio": str(audio), "audio_sha256": hashlib.sha256(audio.read_bytes()).hexdigest(),
        "score_sha256": hashlib.sha256(json.dumps(score, sort_keys=True).encode()).hexdigest(),
        "method": "audible unvoiced RMS onset to stable voicing; 5 ms grid; previous vowel excluded; not silent closure duration"}
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    for pinyin in sorted(syllables):
        print(json.dumps({"pinyin": pinyin, "measurements_ms": {row["velocity"]:
            round(row["measurement"]["unvoiced_seconds"] * 1000, 1) if row["measurement"] else None
            for row in rows if row["pinyin"] == pinyin}}), flush=True)


if __name__ == "__main__":
    main()
