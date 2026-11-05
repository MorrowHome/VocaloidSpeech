"""Fix the reference-language error using native-Mandarin training data.

Reuses the already verified Chinese acoustic model and native calibration.
No new models are downloaded; final PCM remains original V4 Meng.
"""

import argparse
import hashlib
import json
from pathlib import Path
import sys
import time
import wave

import numpy as np
import sherpa_onnx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from audio_evidence import inspect_pcm16
from evaluate_continuous_prosody import AcousticTeacher
from narration_engine import NarrationEngine, copy_with_gain
from native_engine import FixedScore
from prosody_transfer import pitch_fidelity, pitch_track, transfer_score, read_pcm16
from audit_prosody_intelligibility import normalize, edit_distance

VOICE = "BK8H76TAEHXWSKDB"


def join(paths, output):
    with wave.open(str(output), "wb") as target:
        target.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
        for index, path in enumerate(paths):
            if index:
                target.writeframes(bytes(round(.65 * 44100) * 2))
            with wave.open(str(path), "rb") as source:
                assert (source.getframerate(), source.getsampwidth(), source.getnchannels()) == (44100, 2, 1)
                target.writeframes(source.readframes(source.getnframes()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--case", action="append", choices=["exclamation", "dialogue"], help="Default: both")
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    debug, clips = out / "debug", out / "clips"
    debug.mkdir(); clips.mkdir()
    teacher = AcousticTeacher(ROOT / ".research/fastspeech2/fastspeech2_csmsc_onnx_0.2.0",
        ROOT / ".research/route-review/hifigan_csmsc_onnx_0.2.0/hifigan_csmsc.onnx", ROOT / ".research/route-review")
    if teacher.model_info["reference_training_language"] != "zh-CN" or teacher.model_info["cross_language_reference"]:
        raise ValueError("Native Mandarin reference is required")
    calibration_raw = json.loads((ROOT / "outputs/continuous-prosody-v1/debug/native_calibration.json").read_text(encoding="utf-8"))
    calibration = {key: calibration_raw[key] for key in ("pitch_bias_cents", "dyn_db_per_unit")}
    asr_dir = ROOT / ".research/route-review/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17"
    asr = sherpa_onnx.OfflineRecognizer.from_sense_voice(model=str(asr_dir / "model.int8.onnx"),
        tokens=str(asr_dir / "tokens.txt"), num_threads=2, language="zh", use_itn=False)

    def recognize(samples, sample_rate, expected):
        stream = asr.create_stream()
        stream.accept_waveform(sample_rate, np.asarray(samples, dtype=np.float32))
        asr.decode_stream(stream)
        target, actual = normalize(expected), normalize(stream.result.text)
        return {"text": stream.result.text, "CER": edit_distance(target, actual) / len(target)}

    sources = {"exclamation": ROOT / "outputs/emotive-transfer-v1/report.json",
        "dialogue": ROOT / "outputs/emotive-transfer-dialogue/report.json"}
    results = []
    with (out / "native.jsonl").open("x", encoding="utf-8") as stream:
        def log(event, **fields):
            stream.write(json.dumps({"event": event, **fields}, ensure_ascii=False) + "\n")
            stream.flush()
        with NarrationEngine(Path(r"D:\POCALOID5ESV\Editor"),
                Path(r"C:\Program Files\Common Files\VOCALOID6\Explib"), None, log) as narrator:
            register = None
            for case in args.case or ["exclamation", "dialogue"]:
                old = json.loads(sources[case].read_text(encoding="utf-8"))
                text = old["text"]
                baseline, rejected = Path(old["baseline"]), Path(old["samples"][0]["file"])
                if hashlib.sha256(rejected.read_bytes()).hexdigest() != old["samples"][0]["sha256"]:
                    raise ValueError("Rejected control artifact changed")
                started = time.perf_counter()
                reference, prediction = teacher.generate(text)
                reference_track = pitch_track(reference, 24000)
                reference_asr = recognize(reference, 24000, text)
                if reference_asr["CER"] > .1:
                    raise ValueError("Mandarin reference failed text check")
                if register is None:
                    register = 63 - float(np.median(reference_track["midi"][reference_track["voiced"]]))
                # Same duration and loudness as the previous baseline. Only
                # its global time scale is matched; all local tones/timing
                # remain the Chinese model's learned result.
                baseline_stats = inspect_pcm16(baseline)
                rate = prediction["reference_seconds"] / (baseline_stats["duration_seconds"] - .5 - .009)
                score, mapping = transfer_score(prediction, reference, reference_track, pitch_shift=register,
                    calibration=calibration, onset="vowel", rate=rate)
                raw = debug / f"{case}.native.wav"
                try:
                    native = narrator.engine.render_fixed(VOICE, raw, FixedScore.from_dict(score))
                finally:
                    narrator.engine.release_sequence()
                actual, sr = read_pcm16(raw)
                native_asr = recognize(actual, sr, text)
                fidelity = pitch_fidelity(pitch_track(actual, sr), reference_track,
                    pitch_shift=register, lead_seconds=mapping["preroll_seconds"], rate=rate)
                target = clips / f"{case}_mandarin_v4.wav"
                gain = copy_with_gain(raw, target, True)
                stats = inspect_pcm16(target)
                if stats["clipped_samples"] or native_asr["CER"] > .1:
                    raise ValueError("Native Mandarin output failed PCM/text check")
                three = clips / f"{case}_rules_then_rejected_then_mandarin.wav"
                pair = clips / f"{case}_rejected_then_mandarin.wav"
                join([baseline, rejected, target], three)
                join([rejected, target], pair)
                (debug / f"{case}.alignment.json").write_text(json.dumps(prediction, ensure_ascii=False, indent=2), encoding="utf-8")
                (debug / f"{case}.score.json").write_text(json.dumps(score, ensure_ascii=False, indent=2), encoding="utf-8")
                np.savez(debug / f"{case}.reference_f0.npz", **reference_track)
                row = {"case": case, "text": text, "baseline": str(baseline), "rejected_english_reference": str(rejected),
                    "mandarin_reference_v4": str(target), "comparison": str(pair), "three_way": str(three),
                    "comparison_order": ["previous English-reference experiment", "native Mandarin reference correction"],
                    "reference_asr": reference_asr, "native_asr": native_asr, "fidelity": fidelity,
                    "duration_seconds": stats["duration_seconds"], "rms_dbfs": stats["rms_dbfs"], "sha256": stats["wav_sha256"],
                    "clipped_samples": stats["clipped_samples"], "mapping": mapping,
                    "native_seconds": native["render_seconds"], "gain_db": gain,
                    "elapsed_with_diagnostics_seconds": time.perf_counter() - started}
                results.append(row)
                print(json.dumps({"case": case, "native_asr": native_asr, "fidelity": fidelity}, ensure_ascii=False), flush=True)
    report = {"voice_id": VOICE, "model_info": teacher.model_info, "samples": results,
        "reference_language_verified": "zh-CN", "emotion_conditioned_model": False,
        "internal_reference_waveform_generated": True, "reference_waveform_exported": False,
        "final_waveform": "original V4 Meng native DSE only", "subjective_quality_accepted": False,
        "fix_scope": "replace unverified cross-language English reference; same native voice, no cloning or handwritten F0 templates"}
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
