"""Experimental text -> learned D/P/E -> legacy VOCALOID score.

Only a pruned FastSpeech 2 encoder and its variance predictors are executed.
No mel decoder, vocoder, reference waveform, or handwritten tone contours.
The pretrained model predicts *phoneme averages*, not frame-level F0.
"""

from dataclasses import asdict, dataclass
import hashlib
import json
import math
from pathlib import Path
import time

import numpy as np
from pypinyin.contrib.tone_convert import to_finals, to_initials

from mandarin_frontend import MandarinFrontend
from mandarin_phonemes import phonemes
from native_engine import FixedScore


@dataclass(frozen=True)
class FastSpeech2Options:
    # The public ONNX archive omits training-set pitch/energy statistics.
    # These are explicit native-voice calibration values, not recovered Hz.
    pitch_center_midi: float = 63.0
    semitones_per_pitch_unit: float = 3.5
    dyn_center: float = 64.0
    dyn_per_energy_unit: float = 8.0
    rate: float = 1.0
    preroll_ms: float = 180.0
    release_ms: float = 220.0

    def validate(self):
        if not all(math.isfinite(v) for v in asdict(self).values()):
            raise ValueError("FastSpeech2 options must be finite")
        if not .5 <= self.rate <= 2 or not 48 <= self.pitch_center_midi <= 78:
            raise ValueError("Unsupported rate or pitch centre")
        if not 0 < self.semitones_per_pitch_unit <= 8 or not 0 <= self.dyn_per_energy_unit <= 16:
            raise ValueError("Unsupported native-voice calibration")
        if not 0 <= self.preroll_ms <= 1000 or not 0 <= self.release_ms <= 1000:
            raise ValueError("Unsupported pre-roll or release")


def syllable_phones(syllable):
    """Match Paddle's strict pypinyin initials/finals and apical vowels."""
    initial = to_initials(syllable.pinyin, strict=True)
    final = to_finals(syllable.pinyin, strict=True)
    if final == "i" and initial in ("z", "c", "s"):
        final = "ii"
    elif final == "i" and initial in ("zh", "ch", "sh", "r"):
        final = "iii"
    if not final:
        raise ValueError(f"Cannot encode syllable {syllable.char!r}")
    return ([initial] if initial else []) + [final + str(syllable.tone)]


def text_tokens(text, frontend, vocabulary):
    normalized, syllables, warnings = frontend.analyze(text)
    tokens, groups = [], []
    for index, syl in enumerate(syllables):
        start = len(tokens)
        tokens.extend(syllable_phones(syl))
        groups.append({"char": syl.char, "pinyin": syl.pinyin, "tone": syl.tone,
            "phonemes": phonemes(syl.pinyin), "token_start": start, "token_end": len(tokens)})
        # A learned sp duration represents punctuation; no hand-set pause length.
        # Terminal silence is supplied by the deliberate native release instead.
        if syl.pause_ms and index + 1 < len(syllables):
            tokens.append("sp")
    unknown = sorted(set(tokens) - vocabulary.keys())
    if unknown:
        raise ValueError(f"FastSpeech2 vocabulary does not cover {unknown}; no unknown/silence fallback")
    return normalized, tokens, groups, warnings


class FastSpeech2Predictor:
    def __init__(self, model_dir: Path, threads=2):
        import onnxruntime as ort
        self.model_dir = Path(model_dir).resolve(strict=True)
        self.manifest = json.loads((self.model_dir / "predictor.json").read_text(encoding="utf-8"))
        model = self.model_dir / self.manifest["predictor_file"]
        actual_hash = hashlib.sha256(model.read_bytes()).hexdigest()
        if actual_hash != self.manifest["predictor_sha256"]:
            raise ValueError("FastSpeech2 predictor does not match its preparation manifest")
        vocabulary_path = self.model_dir / "phone_id_map.txt"
        if hashlib.sha256(vocabulary_path.read_bytes()).hexdigest() != self.manifest["phone_vocabulary_sha256"]:
            raise ValueError("FastSpeech2 vocabulary differs from the reviewed export")
        self.vocabulary = {}
        for line in vocabulary_path.read_text(encoding="utf-8").splitlines():
            phone, identifier = line.split()
            self.vocabulary[phone] = int(identifier)
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = threads
        opts.inter_op_num_threads = 1
        self.session = ort.InferenceSession(str(model), opts, providers=["CPUExecutionProvider"])
        self.frontend = MandarinFrontend()

    def predict(self, text):
        total_started = time.perf_counter()
        normalized, tokens, groups, warnings = text_tokens(text, self.frontend, self.vocabulary)
        ids = np.asarray([self.vocabulary[token] for token in tokens], dtype=np.int64)
        frontend_seconds = time.perf_counter() - total_started
        started = time.perf_counter()
        values = self.session.run(self.manifest["output_names"], {self.manifest["input_name"]: ids})
        elapsed = time.perf_counter() - started
        duration, pitch, energy = (np.asarray(v).reshape(-1) for v in values)
        if not (len(duration) == len(pitch) == len(energy) == len(tokens)):
            raise ValueError("FastSpeech2 predictions do not align with input phonemes")
        if not all(np.isfinite(v).all() for v in (duration, pitch, energy)):
            raise ValueError("Non-finite model prediction")
        if np.any(duration < 0) or not np.allclose(duration, np.rint(duration)):
            raise ValueError("Expected non-negative integer acoustic-frame durations")
        return {"source_text": text, "normalized_text": normalized, "warnings": warnings,
            "tokens": tokens, "phone_ids": ids.tolist(), "groups": groups,
            "duration_frames": duration.astype(np.int64).tolist(), "pitch_normalized": pitch.tolist(),
            "energy_normalized": energy.tolist(), "prediction_seconds": elapsed,
            "frontend_seconds": frontend_seconds, "prediction_total_seconds": time.perf_counter() - total_started,
            "model": self.manifest["source"], "predictor_sha256": self.manifest["predictor_sha256"],
            "frame_seconds": self.manifest["frame_seconds"], "pitch_granularity": "phoneme-average",
            "mel_decoder_executed": False, "vocoder_executed": False, "reference_audio_generated": False}


def _smooth_value(tick, anchors):
    import bisect
    index = bisect.bisect_right(anchors, (tick, math.inf))
    if index == 0:
        return anchors[0][1]
    if index == len(anchors):
        return anchors[-1][1]
    t0, v0 = anchors[index - 1]
    t1, v1 = anchors[index]
    fraction = (tick - t0) / (t1 - t0)
    fraction = fraction * fraction * (3 - 2 * fraction)
    return v0 + (v1 - v0) * fraction


def prediction_to_score(prediction, options=None):
    """Use learned syllable timing and pitch/energy targets with safe interpolation.

    Duration is a count of training acoustic frames, not milliseconds/ticks.
    Initial/final durations are summed for each native syllable; consonant
    durations *within* that note are not calibrated in this first experiment.
    """
    opts = options or FastSpeech2Options()
    opts.validate()
    raw_duration = np.asarray(prediction["duration_frames"], dtype=float)
    if not np.isfinite(raw_duration).all() or not np.allclose(raw_duration, np.rint(raw_duration)):
        raise ValueError("Durations must be finite integer frame counts")
    duration = raw_duration.astype(np.int64)
    pitch = np.asarray(prediction["pitch_normalized"], dtype=float)
    energy = np.asarray(prediction["energy_normalized"], dtype=float)
    if not (len(duration) == len(pitch) == len(energy) == len(prediction["tokens"])):
        raise ValueError("Prediction lengths differ")
    if not len(duration) or (duration < 0).any() or not np.isfinite(pitch).all() or not np.isfinite(energy).all():
        raise ValueError("Invalid prediction")
    frame_seconds = prediction["frame_seconds"] / opts.rate
    if not math.isfinite(frame_seconds) or not 0 < frame_seconds <= .1:
        raise ValueError("Invalid training frame duration")
    # Native score: 480 PPQN at 120 BPM => 960 ticks/second.
    lead = round(opts.preroll_ms * .96)
    edges = lead + np.rint(np.r_[0, np.cumsum(duration)] * frame_seconds * 960).astype(np.int64)
    notes = []
    for group in prediction["groups"]:
        begin, end = group["token_start"], group["token_end"]
        if not 0 <= begin < end <= len(duration) or edges[end] <= edges[begin]:
            raise ValueError("A syllable has no representable predicted duration")
        notes.append({"position": int(edges[begin]), "duration": int(edges[end] - edges[begin]),
            "number": round(opts.pitch_center_midi), "lyric": group["char"], "phonemes": group["phonemes"],
            "velocity": 64, "expression": {"opening": 109}})
    end_tick = int(edges[-1] + round(opts.release_ms * .96))
    p_anchors, e_anchors = [], []
    for index, token in enumerate(prediction["tokens"]):
        if token in ("sp", "sil") or edges[index + 1] <= edges[index]:
            continue
        centre = (int(edges[index]) + int(edges[index + 1])) / 2
        p_anchors.append((centre, opts.pitch_center_midi + opts.semitones_per_pitch_unit * pitch[index]))
        e_anchors.append((centre, opts.dyn_center + opts.dyn_per_energy_unit * energy[index]))
    if not p_anchors:
        raise ValueError("No voiced targets")
    base = round(opts.pitch_center_midi)
    pbs = max(12, math.ceil(max(abs(value - base) for _, value in p_anchors) * 8192 / 8191))
    if pbs > 24:
        raise ValueError("Predicted pitch exceeds native PBS range; revise the explicit voice calibration")
    controls = [{"position": 0, "controller": name, "value": value}
        for name, value in (("PBS", pbs), ("BRE", 9), ("BRI", 78), ("CLE", 68), ("POR", 6))]
    grid = sorted({0, end_tick - 1, *range(lead, end_tick, 10)})
    for tick in grid:
        bend = round((_smooth_value(tick, p_anchors) - base) * 8192 / pbs)
        level = round(_smooth_value(tick, e_anchors))
        controls.extend(({"position": tick, "controller": "PIT", "value": bend},
            {"position": tick, "controller": "DYN", "value": max(1, min(127, level))}))
    score = {"notes": notes, "duration": end_tick, "tempo": 12000, "controls": controls, "speech_mode": True}
    FixedScore.from_dict(score)
    return score, {"options": asdict(opts), "duration_seconds": end_tick / 960,
        "pitch_mapping": "native MIDI centre + normalized model pitch * explicit semitone scale; not denormalized Hz",
        "energy_mapping": "normalized model energy mapped to DYN; global RMS matched for listening",
        "timing_mapping": "model initial/final frame durations summed into each syllable; learned sp pauses",
        "velocity": "fixed 64; internal native consonant timing not calibrated",
        "tone_contour_rules_added": False, "native_pbs": pbs,
        "target_midi_min": min(v for _, v in p_anchors), "target_midi_max": max(v for _, v in p_anchors)}
