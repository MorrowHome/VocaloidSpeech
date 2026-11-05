"""Research full continuous prosody and measure the native V4 response.

Unlike the rejected predictor-only experiment, this computes reference PCM
in memory. No reference waveform is cloned, converted, or mixed into output.
"""

import argparse
import hashlib
import json
from pathlib import Path
import sys
import time
import wave
import zipfile

import numpy as np
import onnx
from onnx import helper, TensorProto
import onnxruntime as ort

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from audio_evidence import inspect_pcm16
from fastspeech2_prosody import text_tokens
from mandarin_frontend import MandarinFrontend
from narration_engine import NarrationEngine, copy_with_gain
from native_engine import FixedScore
from prosody_transfer import pitch_fidelity, pitch_track, transfer_score

VOICE = "BK8H76TAEHXWSKDB"


def read_pcm(path):
    with wave.open(str(path), "rb") as wav:
        assert wav.getsampwidth() == 2 and wav.getnchannels() == 1
        return np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2").astype(float) / 32768, wav.getframerate()


class AcousticTeacher:
    def __init__(self, directory, vocoder, work):
        manifest = json.loads((directory / "predictor.json").read_text(encoding="utf-8"))
        model_path = directory / "fastspeech2_csmsc.onnx"
        assert hashlib.sha256(model_path.read_bytes()).hexdigest() == manifest["original_model_sha256"]
        archive = vocoder.parents[1] / "hifigan_csmsc_onnx_0.2.0.zip"
        if hashlib.md5(archive.read_bytes()).hexdigest() != "1a7dc0385875889e46952e50c0994a6b":
            raise ValueError("Vocoder archive differs from the official model registry")
        with zipfile.ZipFile(archive) as package:
            if hashlib.sha256(package.read("hifigan_csmsc_onnx_0.2.0/hifigan_csmsc.onnx")).digest() != hashlib.sha256(vocoder.read_bytes()).digest():
                raise ValueError("Extracted vocoder differs from the verified archive")
        model = onnx.load(model_path)
        shapes = ([1, "phones"], [1, "phones", 1], [1, "phones", 1])
        for name, shape in zip(manifest["output_names"], shapes):
            model.graph.output.append(helper.make_tensor_value_info(name, TensorProto.FLOAT, shape))
        extended = work / "full_acoustic_with_alignment.onnx"
        onnx.save(model, extended)
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 2
        opts.inter_op_num_threads = 1
        self.acoustic = ort.InferenceSession(str(extended), opts, providers=["CPUExecutionProvider"])
        self.vocoder = ort.InferenceSession(str(vocoder), opts, providers=["CPUExecutionProvider"])
        self.vocabulary = {phone: int(identifier) for phone, identifier in
            (line.split() for line in (directory / "phone_id_map.txt").read_text(encoding="utf-8").splitlines())}
        self.frontend = MandarinFrontend()
        self.frame_seconds = manifest["frame_seconds"]
        self.model_info = {"acoustic": manifest["source"], "vocoder_sha256": hashlib.sha256(vocoder.read_bytes()).hexdigest(),
            "reference_training_language": "zh-CN", "reference_corpus": "CSMSC/BZNSYP standard Mandarin single female speaker",
            "cross_language_reference": False,
            "reference_sample_rate": 24000, "waveform_computed": True,
            "vocoder_source": "PaddleSpeech hifigan_csmsc_onnx_0.2.0; original ZIP MD5 1a7dc0385875889e46952e50c0994a6b"}

    def generate(self, text):
        normalized, tokens, groups, warnings = text_tokens(text, self.frontend, self.vocabulary)
        ids = np.asarray([self.vocabulary[t] for t in tokens], dtype=np.int64)
        started = time.perf_counter()
        mel, d, p, e = self.acoustic.run(None, {"text": ids})
        acoustic_seconds = time.perf_counter() - started
        started = time.perf_counter()
        samples = self.vocoder.run(None, {"logmel": mel})[0].reshape(-1)
        vocoder_seconds = time.perf_counter() - started
        d = np.asarray(d).reshape(-1)
        assert len(d) == len(tokens) and np.all(d >= 0) and np.allclose(d, np.rint(d))
        assert mel.shape[0] == np.sum(d) and abs(len(samples) - np.sum(d) * 300) <= 600
        if not np.isfinite(samples).all() or float(np.sqrt(np.mean(samples ** 2))) < 1e-4:
            raise ValueError("Invalid internal reference waveform")
        return samples, {"source_text": text, "normalized_text": normalized, "tokens": tokens, "groups": groups,
            "duration_frames": d.astype(int).tolist(), "frame_seconds": self.frame_seconds,
            "pitch_normalized": np.asarray(p).reshape(-1).tolist(), "energy_normalized": np.asarray(e).reshape(-1).tolist(),
            "warnings": warnings, "reference_seconds": len(samples) / 24000,
            "acoustic_seconds": acoustic_seconds, "vocoder_seconds": vocoder_seconds}


def calibrate(narrator, debug):
    conditions = [(60, 64), (63, 64), (67, 64), (63, 48), (63, 80), (63, 64)]
    notes, controls = [], [{"position": 0, "controller": k, "value": v} for k, v in
        (("PBS", 12), ("PIT", 0), ("BRE", 9), ("BRI", 78), ("CLE", 68), ("POR", 6))]
    for i, (midi, dyn) in enumerate(conditions):
        start = 240 + i * 672
        notes.append({"position": start, "duration": 480, "number": midi, "lyric": "啊", "phonemes": "a",
            "velocity": 64, "expression": {"opening": 109}})
        controls.append({"position": 0 if i == 0 else start - 70, "controller": "DYN", "value": dyn})
    score = {"notes": notes, "controls": controls, "duration": notes[-1]["position"] + 720, "speech_mode": True}
    path = debug / "native_calibration.wav"
    try:
        native = narrator.engine.render_fixed(VOICE, path, FixedScore.from_dict(score))
    finally:
        narrator.engine.release_sequence()
    data, sr = read_pcm(path)
    track = pitch_track(data, sr)
    rows = []
    for note, (_, dyn) in zip(notes, conditions):
        a, b = note["position"] / 960 + .12, (note["position"] + note["duration"]) / 960 - .08
        keep = track["voiced"] & (track["times"] >= a) & (track["times"] <= b)
        if np.count_nonzero(keep) < 10:
            raise ValueError("Native calibration note has insufficient voiced frames")
        segment = data[round(a * sr):round(b * sr)]
        measured = float(np.median(track["midi"][keep]))
        rows.append({"command_midi": note["number"], "DYN": dyn, "measured_midi": measured,
            "pitch_error_cents": (measured - note["number"]) * 100,
            "rms_dbfs": float(20 * np.log10(np.sqrt(np.mean(segment ** 2))))})
    dynamics = [r for r in rows if r["command_midi"] == 63]
    slope, _ = np.polyfit([r["DYN"] for r in dynamics], [r["rms_dbfs"] for r in dynamics], 1)
    result = {"pitch_bias_cents": float(np.median([r["pitch_error_cents"] for r in rows])),
        "dyn_db_per_unit": float(slope), "rows": rows, "native_seconds": native["render_seconds"]}
    if abs(result["pitch_bias_cents"]) > 100 or not .01 < slope < 2:
        raise ValueError("Native response calibration failed")
    (debug / "native_calibration.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return {k: result[k] for k in ("pitch_bias_cents", "dyn_db_per_unit")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cases", type=int, default=2)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    debug, clips = out / "debug", out / "clips"
    debug.mkdir(); clips.mkdir()
    model_dir = ROOT / ".research/fastspeech2/fastspeech2_csmsc_onnx_0.2.0"
    vocoder = ROOT / ".research/route-review/hifigan_csmsc_onnx_0.2.0/hifigan_csmsc.onnx"
    teacher = AcousticTeacher(model_dir, vocoder, ROOT / ".research/route-review")
    old_root = ROOT / "outputs/fastspeech2-direct-v1"
    old = json.loads((old_root / "samples.json").read_text(encoding="utf-8"))
    results, register_shift = [], None
    with (out / "native.jsonl").open("x", encoding="utf-8") as stream:
        def log(event, **fields):
            stream.write(json.dumps({"event": event, **fields}, ensure_ascii=False) + "\n")
            stream.flush()
        with NarrationEngine(Path(r"D:\POCALOID5ESV\Editor"),
                Path(r"C:\Program Files\Common Files\VOCALOID6\Explib"), None, log) as narrator:
            calibration = calibrate(narrator, debug)
            print(json.dumps({"calibration": calibration}), flush=True)
            for row in old["samples"][:args.cases]:
                label, text = row["case"], row["text"]
                reference, prediction = teacher.generate(text)
                analysis_started = time.perf_counter()
                reference_track = pitch_track(reference, 24000)
                if register_shift is None:
                    register_shift = 63 - float(np.median(reference_track["midi"][reference_track["voiced"]]))
                # Match the baseline's total duration for this diagnostic A/B,
                # keeping all relative timing and continuous tone movement.
                rate = prediction["reference_seconds"] / (row["A_current_rules"]["duration_seconds"] - .5 - .009)
                (debug / f"{label}.reference_alignment.json").write_text(json.dumps(prediction, ensure_ascii=False, indent=2), encoding="utf-8")
                np.savez(debug / f"{label}.reference_analysis.npz", **reference_track)
                analysis_seconds = time.perf_counter() - analysis_started
                modes = []
                for onset in ("syllable", "vowel"):
                    score, mapping = transfer_score(prediction, reference, reference_track,
                        pitch_shift=register_shift, calibration=calibration, onset=onset, rate=rate)
                    raw = debug / f"{label}_{onset}.native.wav"
                    try:
                        native = narrator.engine.render_fixed(VOICE, raw, FixedScore.from_dict(score))
                    finally:
                        narrator.engine.release_sequence()
                    data, sr = read_pcm(raw)
                    fidelity = pitch_fidelity(pitch_track(data, sr), reference_track,
                        pitch_shift=register_shift, lead_seconds=mapping["preroll_seconds"], rate=rate)
                    target = clips / f"{label}_{onset}.wav"
                    gain = copy_with_gain(raw, target, True)
                    stats = inspect_pcm16(target)
                    if stats["clipped_samples"]:
                        raise ValueError("Native output clipped")
                    result = {"onset": onset, "file": str(target), "fidelity": fidelity,
                        "duration_seconds": stats["duration_seconds"], "rms_dbfs": stats["rms_dbfs"],
                        "sha256": stats["wav_sha256"], "native_seconds": native["render_seconds"], "gain_db": gain,
                        "mapping": mapping}
                    modes.append(result)
                    (debug / f"{label}_{onset}.score.json").write_text(json.dumps(score, ensure_ascii=False, indent=2), encoding="utf-8")
                    print(json.dumps({"case": label, "onset": onset, "fidelity": fidelity}, ensure_ascii=False), flush=True)
                b_data, b_sr = read_pcm(Path(row["B_fastspeech2"]["file"]))
                rejected_metrics = pitch_fidelity(pitch_track(b_data, b_sr), reference_track,
                    pitch_shift=register_shift, lead_seconds=.18)
                results.append({"case": label, "text": text, "baseline_file": row["A_current_rules"]["file"],
                    "reference_prediction": prediction, "reference_analysis_seconds": analysis_seconds,
                    "rejected_predictor_only_fidelity": rejected_metrics, "modes": modes})
    report = {"voice_id": VOICE, "internal_reference_audio_generated": True,
        "reference_audio_exported": False, "final_waveform_source": "original V4 Meng native DSE only",
        "emotion_conditioned_teacher": False, "subjective_naturalness_accepted": False,
        "model_info": teacher.model_info, "calibration": calibration, "pitch_register_shift": register_shift,
        "samples": results}
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
