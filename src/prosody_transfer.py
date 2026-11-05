"""Research: continuous reference prosody -> original VOCALOID parameters.

Reference PCM is analysed only. Final audio is synthesized by the native
legacy voicebank, never by converting or mixing the reference waveform.
"""

import math
import wave

import numpy as np

from native_engine import FixedScore


def read_pcm16(path):
    with wave.open(str(path), "rb") as source:
        if source.getsampwidth() != 2 or source.getnchannels() != 1:
            raise ValueError("Expected mono PCM16")
        samples = np.frombuffer(source.readframes(source.getnframes()), dtype="<i2").astype(float) / 32768
        return samples, source.getframerate()


def pitch_track(samples, sample_rate, step=.005):
    import parselmouth
    sound = parselmouth.Sound(np.asarray(samples, dtype=np.float64), sampling_frequency=sample_rate)
    pitch = sound.to_pitch_ac(time_step=step, pitch_floor=75, pitch_ceiling=800,
        very_accurate=True, voicing_threshold=.55)
    hz = np.asarray(pitch.selected_array["frequency"])
    strength = np.asarray(pitch.selected_array["strength"])
    voiced = (hz > 0) & (strength >= .55)
    midi = np.zeros_like(hz)
    midi[voiced] = 69 + 12 * np.log2(hz[voiced] / 440)
    return {"times": pitch.xs(), "hz": hz, "midi": midi, "voiced": voiced,
        "strength": strength, "sample_rate": sample_rate, "step_seconds": step}


def transfer_score(prediction, samples, track, *, pitch_shift, calibration, onset="vowel", rate=1., energy_reference_dbfs=None):
    """Keep continuous log-F0 and vowel-level emphasis, with measured calibration."""
    if onset not in ("syllable", "vowel") or not .5 <= rate <= 2:
        raise ValueError("Invalid prosody transfer mode/rate")
    duration = np.asarray(prediction["duration_frames"], dtype=float)
    if not np.isfinite(duration).all() or np.any(duration < 0):
        raise ValueError("Invalid learned alignment")
    edges = np.r_[0, np.cumsum(duration)] * prediction["frame_seconds"]
    groups = prediction["groups"]
    voiced = np.asarray(track["voiced"], dtype=bool)
    times, midi = np.asarray(track["times"])[voiced], np.asarray(track["midi"])[voiced]
    if len(times) < 10:
        raise ValueError("Insufficient reliable continuous F0")
    target = midi + pitch_shift - calibration["pitch_bias_cents"] / 100
    base, pbs, lead, release = 63, 24, .25, .25
    if not np.isfinite(target).all() or np.max(np.abs(target - base)) >= pbs - .1:
        raise ValueError("Continuous F0 exceeds native pitch range")
    notes, boundaries, energy = [], [], []
    samples = np.asarray(samples)
    sample_rate = track["sample_rate"]
    for group in groups:
        a, b = group["token_start"], group["token_end"]
        begin = edges[b - 1] if onset == "vowel" else edges[a]
        end = edges[b]
        if end - begin < .025:
            raise ValueError("Predicted vowel duration is too short")
        boundaries.append([float(begin), float(end)])
        # Estimate accent from the central vowel only. Raw waveform energy
        # contains phonetic attenuation already present in the native bank;
        # sending it directly to DYN would double-gate consonants and vowels.
        vstart = edges[b - 1]
        centre = (vstart + end) / 2
        radius = min(.04, (end - vstart) * .35)
        segment = samples[max(0, round((centre - radius) * sample_rate)):round((centre + radius) * sample_rate)]
        if not len(segment):
            raise ValueError("No aligned reference vowel samples")
        db = 20 * math.log10(max(1e-6, float(np.sqrt(np.mean(segment ** 2)))))
        energy.append((centre, db))
    for i, (group, boundary) in enumerate(zip(groups, boundaries)):
        begin, end = boundary
        if i + 1 < len(groups):
            intervening = prediction["tokens"][group["token_end"]:groups[i + 1]["token_start"]]
            if all(token in ("sp0", "sp1") for token in intervening):
                end = boundaries[i + 1][0]
        start_tick, end_tick = round((lead + begin / rate) * 960), round((lead + end / rate) * 960)
        notes.append({"position": start_tick, "duration": end_tick - start_tick, "number": base,
            "lyric": group["char"], "phonemes": group["phonemes"], "velocity": 64,
            "expression": {"opening": 109}})
    end_tick = round((lead + edges[-1] / rate + release) * 960)
    controls = [{"position": 0, "controller": key, "value": value} for key, value in
        (("PBS", pbs), ("BRE", 9), ("BRI", 78), ("CLE", 68), ("POR", 6))]
    centres = np.asarray([t for t, _ in energy])
    levels = np.asarray([db for _, db in energy])
    # Only slow accent variation, at a measured native dB/DYN slope.
    energy_reference = float(np.median(levels)) if energy_reference_dbfs is None else energy_reference_dbfs
    relative = np.clip(levels - energy_reference, -6, 6)
    slope = calibration["dyn_db_per_unit"]
    if not math.isfinite(slope) or slope <= 0:
        raise ValueError("Native DYN calibration is not monotonic")
    dynamics = np.clip(64 + relative / slope, 44, 84)
    for tick in sorted({0, end_tick - 1, *range(round(lead * 960), end_tick, 5)}):
        source_time = (tick / 960 - lead) * rate
        value = float(np.interp(source_time, times, target))
        bend = round((value - base) * 8192 / pbs)
        dyn = round(float(np.interp(source_time, centres, dynamics)))
        controls.extend(({"position": tick, "controller": "PIT", "value": bend},
            {"position": tick, "controller": "DYN", "value": dyn}))
    score = {"notes": notes, "controls": controls, "duration": end_tick, "tempo": 12000, "speech_mode": True}
    FixedScore.from_dict(score)
    return score, {"onset": onset, "rate": rate, "preroll_seconds": lead, "release_seconds": release,
        "pitch_shift_semitones": pitch_shift, "pitch_source": "continuous voiced F0 analysed from internal reference PCM",
        "native_calibration": calibration, "target_midi_range": [float(np.min(target)), float(np.max(target))],
        "reference_voiced_frames": len(times), "vowel_energy_dbfs": levels.tolist(),
        "energy_reference_dbfs": energy_reference,
        "internal_reference_audio_generated": True, "reference_audio_mixed_into_final": False,
        "written_tone_templates_added": False}


def pitch_fidelity(actual, reference, *, pitch_shift, lead_seconds, rate=1.):
    """Objective transfer error; this is NOT a naturalness or emotion score."""
    t = np.asarray(actual["times"])
    source_t = (t - lead_seconds) * rate
    ref_t, ref_m = np.asarray(reference["times"]), np.asarray(reference["midi"])
    ref_v = np.interp(source_t, ref_t, np.asarray(reference["voiced"], dtype=float), left=0, right=0) >= .99
    active = np.asarray(actual["voiced"]) & ref_v
    voiced_ref_times = ref_t[np.asarray(reference["voiced"])]
    voiced_ref_midi = ref_m[np.asarray(reference["voiced"])]
    desired = np.interp(source_t, voiced_ref_times, voiced_ref_midi) + pitch_shift
    if np.count_nonzero(active) < 10:
        raise ValueError("Too few jointly voiced frames for fidelity measurement")
    error = (np.asarray(actual["midi"])[active] - desired[active]) * 100
    correlation = np.corrcoef(np.asarray(actual["midi"])[active], desired[active])[0, 1]
    return {"joint_voiced_frames": int(np.count_nonzero(active)),
        "median_absolute_cents": float(np.median(np.abs(error))),
        "p90_absolute_cents": float(np.percentile(np.abs(error), 90)),
        "median_signed_cents": float(np.median(error)), "pitch_correlation": float(correlation),
        "reference_voiced_recall": float(np.count_nonzero(active) / max(1, np.count_nonzero(ref_v))),
        "purpose": "F0/timing transfer fidelity only; no subjective quality conclusion"}
