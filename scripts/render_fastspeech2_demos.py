"""Same-text V4 Meng A/B: current read rules vs direct FastSpeech2 D/P/E.

No reference audio is created. Every clip is rendered by the installed DSE
engine and verified as non-silent PCM. The desktop default is not changed.
"""

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys
import time
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from audio_evidence import inspect_pcm16
from fastspeech2_prosody import FastSpeech2Options, FastSpeech2Predictor, prediction_to_score
from mandarin_prosody import SpeechOptions
from narration_engine import NarrationEngine, copy_with_gain
from native_engine import FixedScore

VOICE = "BK8H76TAEHXWSKDB"
CASES = (
    ("01_statement", "妈妈说，今天的天气真好。"),
    ("02_dialogue", "别着急，我会一直陪着你。你可以慢慢告诉我。"),
    ("03_question", "你刚才说什么？我们不是已经约好了吗？"),
    ("04_exclamation", "你终于来了！我还以为你不会来了。"),
)


def join_pair(first, second, target):
    with wave.open(str(target), "wb") as joined:
        joined.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
        for index, path in enumerate((first, second)):
            if index:
                joined.writeframes(bytes(round(.65 * 44100) * 2))
            with wave.open(str(path), "rb") as source:
                if (source.getnchannels(), source.getsampwidth(), source.getframerate()) != (1, 2, 44100):
                    raise ValueError("Unexpected native audio format")
                joined.writeframes(source.readframes(source.getnframes()))
    return inspect_pcm16(target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", type=Path, default=ROOT / ".research/fastspeech2/fastspeech2_csmsc_onnx_0.2.0")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--text", action="append", help="Repeat for custom comparison sentences")
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("--rate", type=float, default=1.)
    parser.add_argument("--pitch-center", type=float, default=63.)
    parser.add_argument("--pitch-scale", type=float, default=3.5)
    parser.add_argument("--energy-scale", type=float, default=8.)
    parser.add_argument("--engine-dir", type=Path, default=Path(r"D:\POCALOID5ESV\Editor"))
    parser.add_argument("--expression-dir", type=Path, default=Path(r"C:\Program Files\Common Files\VOCALOID6\Explib"))
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    clips, debug = out / "clips", out / "debug"
    clips.mkdir(); debug.mkdir()
    load_started = time.perf_counter()
    predictor = FastSpeech2Predictor(args.model_dir, args.threads)
    load_seconds = time.perf_counter() - load_started
    options = FastSpeech2Options(pitch_center_midi=args.pitch_center,
        semitones_per_pitch_unit=args.pitch_scale, dyn_per_energy_unit=args.energy_scale, rate=args.rate)
    options.validate()
    cases = [(f"{i + 1:02d}_custom", text) for i, text in enumerate(args.text)] if args.text else CASES
    results = []
    with (out / "native.jsonl").open("x", encoding="utf-8") as stream:
        def log(event, **fields):
            stream.write(json.dumps({"event": event, **fields}, ensure_ascii=False) + "\n")
            stream.flush()
        with NarrationEngine(args.engine_dir, args.expression_dir, None, log) as narrator:
            bank = next((b for b in narrator.banks if b["compID"] == VOICE), None)
            if not bank or bank["language_id"] != 4:
                raise ValueError("V4 Meng is not registered; no voice fallback")
            for label, text in cases:
                a = clips / f"{label}_A_rules.wav"
                b = clips / f"{label}_B_fastspeech2.wav"
                baseline = narrator.render(text, VOICE, SpeechOptions(), a,
                    reference_options={"style": "read", "rate": args.rate}, keep_debug=True)
                fs2_started = time.perf_counter()
                prediction = predictor.predict(text)
                score, mapping = prediction_to_score(prediction, options)
                (debug / f"{label}.prediction.json").write_text(json.dumps(prediction, ensure_ascii=False, indent=2), encoding="utf-8")
                (debug / f"{label}.score.json").write_text(json.dumps({"score": score, "mapping": mapping}, ensure_ascii=False, indent=2), encoding="utf-8")
                raw = debug / f"{label}.native.wav"
                try:
                    native = narrator.engine.render_fixed(VOICE, raw, FixedScore.from_dict(score))
                    raw_stats = inspect_pcm16(raw)
                finally:
                    narrator.engine.release_sequence()
                gain = copy_with_gain(raw, b, True, target_rms_dbfs=-24)
                stats = inspect_pcm16(b)
                if stats["frames"] != raw_stats["frames"] or stats["clipped_samples"]:
                    raise ValueError("Invalid/overloaded normalized FastSpeech2 clip")
                experiment = {"file": str(b), "voice_id": VOICE, "frames": stats["frames"],
                    "duration_seconds": stats["duration_seconds"], "rms_dbfs": stats["rms_dbfs"],
                    "clipped_samples": stats["clipped_samples"], "sha256": stats["wav_sha256"],
                    "gain_db": gain, "native_seconds": native["render_seconds"],
                    "prediction_seconds": prediction["prediction_seconds"],
                    "frontend_seconds": prediction["frontend_seconds"],
                    "elapsed_seconds": time.perf_counter() - fs2_started, "mapping": mapping}
                a_stats = inspect_pcm16(a)
                if a_stats["clipped_samples"]:
                    raise ValueError("Baseline is clipped")
                baseline["rms_dbfs"] = a_stats["rms_dbfs"]
                pair = clips / f"{label}_AB.wav"
                pair_stats = join_pair(a, b, pair)
                row = {"case": label, "text": text, "A_current_rules": baseline, "B_fastspeech2": experiment,
                    "pair": {"file": str(pair), "order": ["A_current_rules", "B_fastspeech2"],
                        "gap_seconds": .65, "duration_seconds": pair_stats["duration_seconds"]}}
                results.append(row)
                print(json.dumps({"case": label, "A_audio_seconds": round(baseline["duration_seconds"], 3),
                    "B_audio_seconds": round(stats["duration_seconds"], 3),
                    "B_predictor_ms": round(prediction["prediction_seconds"] * 1000, 2),
                    "B_native_seconds": round(native["render_seconds"], 3)}, ensure_ascii=False), flush=True)
    report = {"schema": "vocaloid-speech/fastspeech2-experiment-v1", "voice_id": VOICE,
        "backend": "installed native DSE + original V4 Meng; no voice clone or audio resynthesis",
        "predictor_load_seconds": load_seconds, "model": predictor.manifest,
        "calibration": asdict(options), "reference_audio_generated": False,
        "mel_decoder_executed": False, "neural_vocoder_executed": False,
        "emotion_conditioned_model": False, "subjective_quality_accepted": False,
        "comparison": "same texts/voice; both RMS targets -24 dBFS, natural timing retained, no speed matching",
        "baseline": "current reference read style + connected articulation, not legacy --prosody rules",
        "limits": ["phoneme-averaged pitch; no full intra-vowel tone curve",
            "explicit normalized-pitch/energy calibration, no recovered training-set Hz",
            "native consonant velocity fixed at 64; only total syllable duration follows model"],
        "samples": results}
    (out / "samples.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
