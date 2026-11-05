"""Evaluate optional, measured VEL corrections against the accepted Mandarin WAVs.

All baseline PIT/DYN, notes, pauses, voice and model outputs remain unchanged.
Ambiguous consonants stay at VEL64. A curve prediction is not an audio result.
"""

import argparse
from contextlib import nullcontext
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
import sherpa_onnx
from pypinyin.contrib.tone_convert import to_initials

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from audio_evidence import inspect_pcm16
from consonant_timing import audible_attack, velocity_for_attack
from evaluate_continuous_prosody import AcousticTeacher
from narration_engine import NarrationEngine, copy_with_gain
from native_engine import FixedScore
from prosody_transfer import pitch_fidelity, pitch_track, read_pcm16
from render_mandarin_transfer import join
from audit_prosody_intelligibility import normalize, edit_distance


def landmarks(wave, sample_rate, track, prediction, rate=1., lead=0.):
    edges = np.r_[0, np.cumsum(prediction["duration_frames"])] * prediction["frame_seconds"]
    result = []
    for group in prediction["groups"]:
        initial = to_initials(group["pinyin"], strict=True)
        # Voiced initials have no unvoiced landmark. Stops/affricates also
        # contain silent closure, which an audible-noise detector cannot
        # compare reliably across two different synthesis engines.
        if initial not in ("f", "h", "s", "sh", "x"):
            result.append(None)
            continue
        a, b = group["token_start"], group["token_end"]
        result.append(audible_attack(wave, sample_rate, track, lead + edges[b - 1] / rate,
            lead + max(0., edges[a] - .035) / rate, lead + edges[b] / rate))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--calibration", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, default=ROOT / "outputs/mandarin-reference-fix-v1/report.json")
    parser.add_argument("--measure-only", action="store_true", help="Inspect/plan without a new native render")
    args = parser.parse_args()
    baseline_path = args.baseline.resolve()
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    calibration = json.loads(args.calibration.read_text(encoding="utf-8"))
    if baseline["voice_id"] != calibration["voice_id"] or baseline["voice_id"] != "BK8H76TAEHXWSKDB":
        raise ValueError("Only the measured V4 Meng bank may use this calibration")
    if calibration["engine_version"] != "6.1.0.1":
        raise ValueError("Calibration engine version differs")
    if hashlib.sha256(Path(calibration["audio"]).read_bytes()).hexdigest() != calibration["audio_sha256"]:
        raise ValueError("Calibration audio changed")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    debug, clips = out / "debug", out / "clips"
    debug.mkdir(); clips.mkdir()
    teacher = AcousticTeacher(ROOT / ".research/fastspeech2/fastspeech2_csmsc_onnx_0.2.0",
        ROOT / ".research/route-review/hifigan_csmsc_onnx_0.2.0/hifigan_csmsc.onnx", ROOT / ".research/route-review")
    if teacher.model_info["reference_training_language"] != "zh-CN" or teacher.model_info["cross_language_reference"]:
        raise ValueError("Native Mandarin reference required")
    asr_dir = ROOT / ".research/route-review/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17"
    asr = None if args.measure_only else sherpa_onnx.OfflineRecognizer.from_sense_voice(
        model=str(asr_dir / "model.int8.onnx"), tokens=str(asr_dir / "tokens.txt"),
        num_threads=2, language="zh", use_itn=False)
    prepared = []
    for row in baseline["samples"]:
        case, mapping = row["case"], row["mapping"]
        baseline_wave = Path(row["mandarin_reference_v4"])
        if hashlib.sha256(baseline_wave.read_bytes()).hexdigest() != row["sha256"]:
            raise ValueError("Accepted baseline audio changed")
        score = json.loads((baseline_path.parent / f"debug/{case}.score.json").read_text(encoding="utf-8"))
        saved = json.loads((baseline_path.parent / f"debug/{case}.alignment.json").read_text(encoding="utf-8"))
        reference, prediction = teacher.generate(row["text"])
        if any(prediction[k] != saved[k] for k in ("tokens", "duration_frames", "groups", "frame_seconds")):
            raise ValueError("Reference alignment changed; comparison would be confounded")
        reference_track = pitch_track(reference, 24000)
        actual, sr = read_pcm16(baseline_wave)
        actual_track = pitch_track(actual, sr)
        rate, lead = mapping["rate"], mapping["preroll_seconds"]
        refs = landmarks(reference, 24000, reference_track, prediction)
        old = landmarks(actual, sr, actual_track, prediction, rate, lead)
        decisions, proposed = [], deepcopy(score)
        for i, (group, r, b) in enumerate(zip(prediction["groups"], refs, old)):
            decision = {"note_index": i, "lyric": group["char"], "pinyin": group["pinyin"],
                "reference": r, "baseline": b}
            if r is None or b is None:
                decision.update(velocity=64, reason="ambiguous_or_voiced_attack")
            else:
                target = r["unvoiced_seconds"] / rate
                decision["target_seconds"] = target
                decision.update(velocity_for_attack(
                    [c for c in calibration["rows"] if c["pinyin"] == group["pinyin"]],
                    baseline_seconds=b["unvoiced_seconds"], target_seconds=target))
            proposed["notes"][i]["velocity"] = decision["velocity"]
            decisions.append(decision)
        restored = deepcopy(proposed)
        for note, original in zip(restored["notes"], score["notes"]):
            note["velocity"] = original["velocity"]
        if restored != score or any(n["velocity"] != 64 for n in score["notes"]):
            raise ValueError("Baseline parameters other than VEL changed")
        FixedScore.from_dict(proposed)
        prepared.append((row, prediction, reference_track, score, proposed, decisions))

    results = []
    with (out / "native.jsonl").open("x", encoding="utf-8") as stream:
        def log(event, **fields):
            stream.write(json.dumps({"event": event, **fields}, ensure_ascii=False) + "\n")
            stream.flush()
        # Planning needs no engine initialization. Every claimed native result
        # below must have a real PCM render, not a DLL/score-file success.
        needs_render = not args.measure_only and any(any(d["velocity"] != 64 for d in p[-1]) for p in prepared)
        context = NarrationEngine(Path(r"D:\POCALOID5ESV\Editor"),
            Path(r"C:\Program Files\Common Files\VOCALOID6\Explib"), None, log) if needs_render else nullcontext(None)
        with context as narrator:
            for row, prediction, ref_track, original, proposed, decisions in prepared:
                case, mapping = row["case"], row["mapping"]
                changed = [d for d in decisions if d["velocity"] != 64]
                result = {"case": case, "text": row["text"], "baseline": row["mandarin_reference_v4"],
                    "decisions": decisions, "changed_notes": len(changed), "accepted_by_measurement": False}
                if changed and not args.measure_only:
                    def render(score, suffix):
                        raw = debug / f"{case}.{suffix}.native.wav"
                        try:
                            native = narrator.engine.render_fixed(baseline["voice_id"], raw, FixedScore.from_dict(score))
                        finally:
                            narrator.engine.release_sequence()
                        wave, sr = read_pcm16(raw)
                        track = pitch_track(wave, sr)
                        measured = landmarks(wave, sr, track, prediction, mapping["rate"], mapping["preroll_seconds"])
                        return raw, native, wave, sr, track, measured
                    raw, native, actual, sr, track, measured = render(proposed, "candidate")
                    failed = []
                    for d in changed:
                        m = measured[d["note_index"]]
                        d["candidate"] = m
                        gain = None if m is None else (abs(d["baseline"]["unvoiced_seconds"] - d["target_seconds"])
                            - abs(m["unvoiced_seconds"] - d["target_seconds"]))
                        shift = None if m is None else m["voicing_seconds"] - d["baseline"]["voicing_seconds"]
                        d["measured_improvement_seconds"], d["voicing_shift_seconds"] = gain, shift
                        if gain is None or gain < .010 - 1e-6 or abs(shift) > .0125:
                            failed.append(d["note_index"])
                    result["rejected_note_indices"] = failed
                    if failed:
                        # Do not iterate renders until a metric looks good.
                        # Keep the accepted baseline if this trial fails.
                        changed = []
                    if changed:
                        fidelity = pitch_fidelity(track, ref_track, pitch_shift=mapping["pitch_shift_semitones"],
                            lead_seconds=mapping["preroll_seconds"], rate=mapping["rate"])
                        stream_asr = asr.create_stream()
                        stream_asr.accept_waveform(sr, np.asarray(actual, dtype=np.float32))
                        asr.decode_stream(stream_asr)
                        expected, recognized = normalize(row["text"]), normalize(stream_asr.result.text)
                        cer = edit_distance(expected, recognized) / len(expected)
                        safe = (fidelity["p90_absolute_cents"] <= row["fidelity"]["p90_absolute_cents"] + 10
                            and fidelity["reference_voiced_recall"] >= row["fidelity"]["reference_voiced_recall"] - .015
                            and cer <= row["native_asr"]["CER"])
                        result.update(native_seconds=native["render_seconds"], fidelity=fidelity,
                            native_asr={"text": stream_asr.result.text, "CER": cer})
                        if safe:
                            target = clips / f"{case}_articulation_v4.wav"
                            copy_with_gain(raw, target, True)
                            stats = inspect_pcm16(target)
                            if stats["clipped_samples"]:
                                raise ValueError("Candidate clipping")
                            comparison = clips / f"{case}_baseline_then_candidate.wav"
                            join([Path(row["mandarin_reference_v4"]), target], comparison)
                            result.update(accepted_by_measurement=True, file=str(target), comparison=str(comparison),
                                sha256=stats["wav_sha256"], clipped_samples=stats["clipped_samples"],
                                retained_note_indices=[d["note_index"] for d in changed])
                (debug / f"{case}.score.json").write_text(json.dumps(proposed, ensure_ascii=False, indent=2), encoding="utf-8")
                results.append(result)
                print(json.dumps({"case": case, "candidates": [
                    {k: d[k] for k in ("note_index", "pinyin", "velocity", "reason")} for d in decisions if d["velocity"] != 64],
                    "accepted_by_measurement": result["accepted_by_measurement"]}, ensure_ascii=False), flush=True)
    report = {"voice_id": baseline["voice_id"], "baseline_report": str(baseline_path),
        "calibration": str(args.calibration.resolve()), "samples": results, "measure_only": args.measure_only,
        "subjective_quality_accepted": False, "app_default_changed": False,
        "only_note_velocity_changed": True, "reference_audio_exported_or_mixed": False,
        "scope": "measured consonant attack matching; does not establish naturalness or emotion"}
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
