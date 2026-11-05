"""Evaluate a Chinese emotion teacher with calibrated original V4 Meng output."""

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
from emotive_teacher import EmotiveTeacher
from narration_engine import NarrationEngine, copy_with_gain
from native_engine import FixedScore
from prosody_transfer import pitch_fidelity, pitch_track, transfer_score, read_pcm16
from audit_prosody_intelligibility import edit_distance, normalize

VOICE = "BK8H76TAEHXWSKDB"


def concatenate(paths, target, gap=.65):
    with wave.open(str(target), "wb") as out:
        out.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
        for index, path in enumerate(paths):
            if index:
                out.writeframes(bytes(round(gap * 44100) * 2))
            with wave.open(str(path), "rb") as source:
                assert (source.getframerate(), source.getnchannels(), source.getsampwidth()) == (44100, 1, 2)
                out.writeframes(source.readframes(source.getnframes()))
    return inspect_pcm16(target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--text", help="Default: exact same text as earlier exclamation comparison")
    parser.add_argument("--emotion", action="append", help="First emotion must be 普通; default 普通/开心/悲伤")
    parser.add_argument("--rate", type=float, help="Default: one shared rate matching neutral to the current rules")
    parser.add_argument("--allow-cross-lingual-reference", action="store_true",
        help="Diagnostic reproduction only: this English-reference Mandarin experiment was rejected")
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    debug, clips = out / "debug", out / "clips"
    debug.mkdir(); clips.mkdir()
    old = json.loads((ROOT / "outputs/fastspeech2-direct-v1/samples.json").read_text(encoding="utf-8"))
    baseline_row = old["samples"][3]
    text = args.text or baseline_row["text"]
    emotions = args.emotion or ["普通", "开心", "悲伤"]
    if emotions[0] != "普通":
        raise ValueError("Neutral must establish a single register and rate for every emotional variant")
    calibration_full = json.loads((ROOT / "outputs/continuous-prosody-v1/debug/native_calibration.json").read_text(encoding="utf-8"))
    calibration = {k: calibration_full[k] for k in ("pitch_bias_cents", "dyn_db_per_unit")}
    load_started = time.perf_counter()
    teacher = EmotiveTeacher(ROOT / ".research/emotivoice",
        allow_cross_lingual_reference=args.allow_cross_lingual_reference)
    model_load_seconds = time.perf_counter() - load_started
    asr_dir = ROOT / ".research/route-review/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17"
    asr = sherpa_onnx.OfflineRecognizer.from_sense_voice(model=str(asr_dir / "model.int8.onnx"),
        tokens=str(asr_dir / "tokens.txt"), num_threads=2, language="zh", use_itn=False)

    def recognize(samples, sr):
        stream = asr.create_stream()
        stream.accept_waveform(sr, np.asarray(samples, dtype=np.float32))
        asr.decode_stream(stream)
        actual = stream.result.text
        expected = normalize(text)
        return {"text": actual, "CER": edit_distance(expected, normalize(actual)) / len(expected)}

    rows = []
    register, energy_reference, common_rate = None, None, args.rate
    with (out / "native.jsonl").open("x", encoding="utf-8") as stream:
        def log(event, **fields):
            stream.write(json.dumps({"event": event, **fields}, ensure_ascii=False) + "\n")
            stream.flush()
        with NarrationEngine(Path(r"D:\POCALOID5ESV\Editor"),
                Path(r"C:\Program Files\Common Files\VOCALOID6\Explib"), None, log) as narrator:
            baseline = clips / "00_current_rules.wav"
            if args.text:
                from mandarin_prosody import SpeechOptions
                baseline_result = narrator.render(text, VOICE, SpeechOptions(), baseline,
                    reference_options={"style": "read"}, keep_debug=True)
                baseline_seconds = baseline_result["duration_seconds"]
            else:
                source = Path(baseline_row["A_current_rules"]["file"])
                if hashlib.sha256(source.read_bytes()).hexdigest() != baseline_row["A_current_rules"]["sha256"]:
                    raise ValueError("Previously accepted baseline artifact changed")
                baseline.write_bytes(source.read_bytes())
                baseline_seconds = baseline_row["A_current_rules"]["duration_seconds"]
            baseline_audio, baseline_sr = read_pcm16(baseline)
            baseline_asr = recognize(baseline_audio, baseline_sr)
            for index, emotion in enumerate(emotions, 1):
                started = time.perf_counter()
                reference, prediction = teacher.generate(text, emotion)
                reference_track = pitch_track(reference, teacher.sample_rate)
                reference_asr = recognize(reference, teacher.sample_rate)
                if reference_asr["CER"] > .15:
                    raise ValueError(f"Internal reference has excessive transcription errors: {reference_asr}")
                if register is None:
                    register = 63 - float(np.median(reference_track["midi"][reference_track["voiced"]]))
                    if common_rate is None:
                        common_rate = prediction["reference_seconds"] / (baseline_seconds - .5 - .009)
                score, mapping = transfer_score(prediction, reference, reference_track, pitch_shift=register,
                    calibration=calibration, onset="vowel", rate=common_rate, energy_reference_dbfs=energy_reference)
                if energy_reference is None:
                    energy_reference = mapping["energy_reference_dbfs"]
                (debug / f"{index:02d}.alignment.json").write_text(json.dumps(prediction, ensure_ascii=False, indent=2), encoding="utf-8")
                (debug / f"{index:02d}.score.json").write_text(json.dumps(score, ensure_ascii=False, indent=2), encoding="utf-8")
                np.savez(debug / f"{index:02d}.reference_f0.npz", **reference_track)
                raw = debug / f"{index:02d}.native.wav"
                try:
                    native = narrator.engine.render_fixed(VOICE, raw, FixedScore.from_dict(score))
                finally:
                    narrator.engine.release_sequence()
                actual, sr = read_pcm16(raw)
                fidelity = pitch_fidelity(pitch_track(actual, sr), reference_track,
                    pitch_shift=register, lead_seconds=mapping["preroll_seconds"], rate=common_rate)
                final = clips / f"{index:02d}_native_{emotion}.wav"
                gain = copy_with_gain(raw, final, True)
                audio_stats = inspect_pcm16(final)
                final_asr = recognize(actual, sr)
                if audio_stats["clipped_samples"] or final_asr["CER"] > max(.15, baseline_asr["CER"]):
                    raise ValueError(f"Final native clip failed PCM/transcription gate: {final_asr}")
                row = {"emotion": emotion, "file": str(final), "fidelity": fidelity, "prediction": prediction,
                    "mapping": mapping, "reference_asr": reference_asr, "native_asr": final_asr,
                    "duration_seconds": audio_stats["duration_seconds"], "rms_dbfs": audio_stats["rms_dbfs"],
                    "clipped_samples": audio_stats["clipped_samples"], "sha256": audio_stats["wav_sha256"],
                    "native_seconds": native["render_seconds"], "gain_db": gain,
                    "elapsed_including_analysis_and_independent_asr_seconds": time.perf_counter() - started}
                rows.append(row)
                print(json.dumps({"emotion": emotion, "fidelity": fidelity, "reference_asr": reference_asr,
                    "native_asr": final_asr, "teacher_seconds": prediction["teacher_seconds"],
                    "native_seconds": native["render_seconds"]}, ensure_ascii=False), flush=True)
    neutral_pair = clips / "compare_current_then_neutral.wav"
    concatenate([baseline, Path(rows[0]["file"])], neutral_pair)
    emotion_preview = clips / "compare_neutral_happy_sad.wav"
    concatenate([Path(row["file"]) for row in rows], emotion_preview)
    report = {"text": text, "voice_id": VOICE, "model_info": teacher.info,
        "model_load_seconds": model_load_seconds, "calibration": calibration,
        "pitch_register_shift": register, "common_rate": common_rate,
        "internal_reference_waveform_generated": True, "reference_waveform_exported": False,
        "final_audio_source": "original V4 Meng native DSE only; no waveform conversion/mixing",
        "global_register_and_rate_shared_across_emotions": True, "global_loudness_matched_for_comparison": True,
        "subjective_quality_accepted": False, "baseline": str(baseline), "baseline_asr": baseline_asr,
        "current_then_neutral": str(neutral_pair), "emotion_preview": str(emotion_preview), "samples": rows}
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
