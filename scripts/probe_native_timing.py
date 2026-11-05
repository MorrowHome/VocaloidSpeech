"""Read native legacy-bank timing after a real, unchanged accepted render."""

import argparse
import ctypes as C
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from audio_evidence import inspect_pcm16
from narration_engine import NarrationEngine
from native_engine import FixedScore, PTR, INT


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--score", type=Path, default=ROOT / "outputs/mandarin-reference-fix-v1/debug/exclamation.score.json")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    source = json.loads(args.score.read_text(encoding="utf-8"))
    score = FixedScore.from_dict(source)
    with (out / "native.jsonl").open("x", encoding="utf-8") as stream:
        def log(event, **fields):
            stream.write(json.dumps({"event": event, **fields}, ensure_ascii=False) + "\n")
            stream.flush()
        with NarrationEngine(Path(r"D:\POCALOID5ESV\Editor"),
                Path(r"C:\Program Files\Common Files\VOCALOID6\Explib"), None, log) as narrator:
            engine = narrator.engine
            prefix = "VIS_VSM_WIVSMNote_"
            functions = {name: engine._bind(engine.vsm, prefix + name, INT, PTR) for name in
                ("consonantOffset", "numPhonemePosition", "numOriginalPhonemePosition", "noteVelocity")}
            phoneme = engine._bind(engine.vsm, prefix + "phonemePosition", INT, PTR, INT)
            original = engine._bind(engine.vsm, prefix + "originalPhonemePosition", INT, PTR, INT)
            rows = []
            try:
                native = engine.render_fixed("BK8H76TAEHXWSKDB", out / "unchanged_native.wav", score)
                part = engine.part_at(engine.track_at(engine.sequence, 0), 0)
                for i, note in enumerate(score.notes):
                    pointer = engine.note_at(part, i)
                    if not pointer:
                        raise ValueError("Missing native note pointer")
                    fields = {name: function(pointer) for name, function in functions.items()}
                    if not all(0 <= fields[key] <= 128 for key in ("numPhonemePosition", "numOriginalPhonemePosition")):
                        raise ValueError("Unexpected native phoneme count")
                    rows.append({"lyric": note.lyric, "phonemes": note.phonemes, "note_tick": note.position,
                        "note_duration": note.duration, **fields,
                        "positions_uninterpreted": [phoneme(pointer, j) for j in range(fields["numPhonemePosition"])],
                        "original_positions_uninterpreted": [original(pointer, j) for j in range(fields["numOriginalPhonemePosition"])]})
            finally:
                engine.release_sequence()
            stats = inspect_pcm16(out / "unchanged_native.wav")
    result = {"voice_id": "BK8H76TAEHXWSKDB", "backend": "DSE", "source_score": str(args.score.resolve()),
        "native_seconds": native["render_seconds"], "PCM": stats, "notes": rows}
    (out / "report.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"native_timing": rows}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
