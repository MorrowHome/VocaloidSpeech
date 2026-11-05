"""Conservative, measured consonant timing for the optional prosody experiment."""

import numpy as np


def audible_attack(samples, sample_rate, pitch, vowel_time, search_start, vowel_end=None):
    """Return attack/voicing landmarks when a measurable unvoiced run exists.

    Relative energy thresholds make this invariant to the listening gain.
    Voiced initials and ambiguous boundaries are left unmeasured.
    """
    samples = np.asarray(samples)
    times = np.asarray(pitch["times"])
    voiced = np.asarray(pitch["voiced"])
    stop = vowel_end if vowel_end is not None else vowel_time + .16
    near = np.flatnonzero((times >= vowel_time - .040) & (times <= min(vowel_time + .085, stop - .012)))
    voice_index = None
    for index in near:
        if index + 2 < len(voiced) and voiced[index:index + 3].all():
            voice_index = int(index)
            break
    if voice_index is None:
        return None
    voice_time = float(times[voice_index])
    # If pitch is already continuous through the search window, this is a
    # sonorant or an unresolved boundary, not an unvoiced attack estimate.
    if voice_index < 2 or voiced[voice_index - 2:voice_index].any():
        return None
    a = max(0, round((vowel_time + (stop - vowel_time) * .25) * sample_rate))
    b = min(len(samples), round((vowel_time + (stop - vowel_time) * .75) * sample_rate))
    vowel = samples[a:b]
    if len(vowel) < sample_rate * .010:
        return None
    rms = float(np.sqrt(np.mean(vowel ** 2)))
    if rms < 1e-5:
        return None
    # Connected speech can go straight from a vowel to a fricative without
    # silence. Exclude the previous voiced vowel instead of mistaking its
    # energy for the start of the consonant. The boundary is pitch-limited,
    # not a claim of sample-accurate phonetic segmentation.
    previous = np.flatnonzero(voiced[:voice_index] & (times[:voice_index] >= search_start))
    clipped_to_previous_voice = bool(len(previous))
    start_time = max(0, search_start)
    if clipped_to_previous_voice:
        start_time = max(start_time, float(times[previous[-1]]) + .005)
    grid = np.arange(start_time, voice_time, .005)
    if len(grid) < 3:
        return None
    energy = []
    for t in grid:
        start = max(0, round((t - .005) * sample_rate))
        end = min(len(samples), round((t + .005) * sample_rate))
        energy.append(float(np.sqrt(np.mean(samples[start:end] ** 2))) if end > start else 0.)
    active = np.asarray(energy) >= rms * 10 ** (-28 / 20)
    # Bridge only one 5 ms interruption in noisy fricatives.
    if len(active) >= 3:
        active[1:-1] |= active[:-2] & active[2:]
    candidates = np.flatnonzero(active)
    if not len(candidates):
        return None
    last = int(candidates[-1])
    if voice_time - grid[last] > .015:
        return None
    first = last
    while first > 0 and active[first - 1]:
        first -= 1
    # An attack touching the window's left edge cannot be measured reliably.
    if (first == 0 and not clipped_to_previous_voice) or last - first < 2:
        return None
    attack = float(grid[first])
    duration = voice_time - attack
    if not .012 <= duration <= .28:
        return None
    return {"attack_seconds": attack, "voicing_seconds": voice_time,
        "unvoiced_seconds": duration, "vowel_rms": rms,
        "previous_voice_boundary": clipped_to_previous_voice and first == 0}


def velocity_for_attack(rows, *, baseline_seconds, target_seconds, maximum_change=24,
        minimum_improvement=.0125):
    """Choose VEL using a real same-syllable response curve and context offset.

    Never extrapolate, invent curves for unmeasured syllables, or alter vowels
    and F0. The returned improvement is a prediction, requiring a fresh native
    render before it may be reported as a measured improvement.
    """
    if not (np.isfinite(baseline_seconds) and np.isfinite(target_seconds)
            and .012 <= baseline_seconds <= .28 and .012 <= target_seconds <= .28):
        return {"velocity": 64, "reason": "invalid_or_unmeasured_attack"}
    measured = sorted((int(row["velocity"]), float(row["measurement"]["unvoiced_seconds"]))
        for row in rows if row.get("measurement"))
    if len(measured) < 4 or len({v for v, _ in measured}) != len(measured):
        return {"velocity": 64, "reason": "insufficient_calibration"}
    velocities, seconds = map(np.asarray, zip(*measured))
    if 64 not in velocities or not np.isfinite(seconds).all() or np.any(seconds <= 0):
        return {"velocity": 64, "reason": "invalid_calibration"}
    if np.max(np.diff(seconds)) > .0051 or seconds[0] - seconds[-1] < .020:
        return {"velocity": 64, "reason": "weak_or_nonmonotonic_response"}
    if not isinstance(maximum_change, int) or not 0 <= maximum_change <= 32:
        raise ValueError("maximum_change must be an integer in 0..32")
    if not np.isfinite(minimum_improvement) or minimum_improvement < .010:
        raise ValueError("minimum_improvement must be at least 10 ms")
    candidates = np.arange(max(64 - maximum_change, int(velocities[0])),
        min(64 + maximum_change, int(velocities[-1])) + 1)
    # A conservative monotonic envelope removes at most 5 ms measurement
    # jitter. Context is anchored to the actual baseline, not an isolated note.
    seconds = np.minimum.accumulate(seconds)
    predicted = baseline_seconds + np.interp(candidates, velocities, seconds) - np.interp(64, velocities, seconds)
    errors = np.abs(predicted - target_seconds)
    # Prefer the smallest parameter change when errors tie.
    best = min(range(len(candidates)), key=lambda i: (round(float(errors[i]), 8), abs(int(candidates[i]) - 64)))
    improvement = abs(baseline_seconds - target_seconds) - float(errors[best])
    if improvement < minimum_improvement:
        return {"velocity": 64, "reason": "improvement_below_measurement_margin",
            "predicted_improvement_seconds": improvement}
    return {"velocity": int(candidates[best]), "reason": "measured_response_candidate",
        "predicted_attack_seconds": float(predicted[best]), "predicted_improvement_seconds": improvement}
