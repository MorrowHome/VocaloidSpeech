"""Speech articulation fixes around the unchanged supplied rule composer.

All changes happen before DSE synthesis. No PCM pitch shifting, AI or
per-character audio concatenation is involved.
"""

from bisect import bisect_right
from copy import deepcopy
import math


PREROLL_MS = 180
RELEASE_MS = 220


def _continuous_dynamics(song):
    """Interpolate stress at vowel centres; never gate connected syllables.

    The supplied per-note envelope puts a release at previous.end + 10,
    inside the next syllable. Keep stress and energy, without that gate.
    """
    energy = song.options.energy
    anchors = []
    for note in song.notes:
        level = max(48, min(100, 62 + 10 * (energy - 1) + 12 * (note.syl.stress - .5) * energy))
        anchors.append((note.start + note.dur * .45, level))
    times = [t for t, _ in anchors]
    step = max(1, round(song.resolution * song.bpm * .010 / 60))
    points = []
    for tick in range(0, song.total_ticks + 1, step):
        index = bisect_right(times, tick)
        if index == 0:
            value = anchors[0][1]
        elif index == len(anchors):
            value = anchors[-1][1]
        else:
            t0, v0 = anchors[index - 1]
            t1, v1 = anchors[index]
            blend = (tick - t0) / (t1 - t0)
            blend = blend * blend * (3 - 2 * blend)
            value = v0 + (v1 - v0) * blend
        points.append((tick, round(value)))
    points.append((song.total_ticks, round(anchors[-1][1])))
    return sorted(dict(points).items())


def _stable_note_base(song, pitch_shift=0):
    """Map responsive voice controls to native note/PIT targets.

    flat_notes in the supplied composer only changes POR; notes still use
    five MIDI anchors. Re-encode their actual target pitch around one MIDI
    base when the native +/-24 semitone range can represent the whole part.
    The error below measures encoding after control response, not difference
    from the unchanged source curve or measured audio fundamental frequency.
    """
    starts = [n.start for n in song.notes]
    pbs_points = sorted(song.controls["S"])
    pbs_times = [t for t, _ in pbs_points]
    absolute = []
    note_indexes = []
    ratio = song.options.tone_strength / 1.35
    vibrato_depth = .6 * (song.options.vibrato / 100) ** 2
    for tick, bend in song.controls["P"]:
        index = max(0, bisect_right(starts, tick) - 1)
        note = song.notes[index]
        pbs = pbs_points[max(0, bisect_right(pbs_times, tick) - 1)][1]
        offset = bend * pbs / 8192
        if ratio <= 1:
            offset *= ratio
        else:
            # Increase movement without driving falling tones below another
            # octave or introducing a hard flat segment at the range boundary.
            magnitude = abs(offset)
            room = max(0, 12 - magnitude)
            extra = room * math.tanh(magnitude * (ratio - 1) / max(room, 1e-9))
            offset = math.copysign(magnitude + extra, offset)
        duration_ms = note.dur * 60000 / song.resolution / song.bpm
        progress = (tick - note.start) / note.dur
        minimum_ms = 200 if song.options.vibrato >= 75 else 320
        if duration_ms >= minimum_ms and .35 < progress < 1:
            fade = math.sin(math.pi * (progress - .35) / .65) ** 2
            offset += vibrato_depth * fade * math.sin(2 * math.pi * 5.4 * (tick - note.start) * 60 / song.resolution / song.bpm)
        absolute.append((tick, note.midi + pitch_shift + offset))
        note_indexes.append(index)
    low, high = min(v for _, v in absolute), max(v for _, v in absolute)
    pivot = round((low + high) / 2)
    # Positive PIT has one fewer representable step than negative PIT.
    required = math.ceil(max(pivot - low, (high - pivot) * 8192 / 8191))
    render_pbs = max(song.options.pbs, required, 1)
    rebased = song.options.flat_notes and render_pbs <= 24
    if not rebased:
        required = math.ceil(max(abs(pitch - song.notes[index].midi - pitch_shift)
            for (_, pitch), index in zip(absolute, note_indexes)) * 8192 / 8191)
        render_pbs = max(song.options.pbs, required, 1)
        if render_pbs > 24:
            raise ValueError("Voice parameters exceed the native pitch range")
    points, error = [], 0.
    for (tick, pitch), index in zip(absolute, note_indexes):
        base = pivot if rebased else song.notes[index].midi + pitch_shift
        value = round((pitch - base) * 8192 / render_pbs)
        if not -8192 <= value <= 8191:
            raise ValueError("Stable speech pitch cannot be represented without clipping")
        points.append((tick, value))
        error = max(error, abs(base + value * render_pbs / 8192 - pitch) * 100)
    for note in song.notes:
        note.midi = pivot if rebased else note.midi + pitch_shift
    song.controls["P"] = points
    song.controls["S"] = [(0, render_pbs)]
    return {"rebased": rebased, "pivot_note": pivot if rebased else None, "source_pbs": song.options.pbs,
        "render_pbs": render_pbs, "max_target_error_cents": error, "pitch_shift_semitones": pitch_shift,
        "intonation_ratio": ratio, "extra_vibrato_depth_semitones": vibrato_depth}


def connected_song(source, pitch_shift=0):
    song = deepcopy(source)
    song.controls["DYN"] = _continuous_dynamics(song)
    pitch = _stable_note_base(song, pitch_shift)
    ticks_per_ms = song.resolution * song.bpm / 60000
    lead, tail = round(PREROLL_MS * ticks_per_ms), round(RELEASE_MS * ticks_per_ms)
    original_end = song.total_ticks
    for note in song.notes:
        note.start += lead
    for name, points in song.controls.items():
        # Source style controls extend by an arbitrary quarter note. Keep a
        # single deliberate release duration, independent of tempo/resolution.
        shifted = {tick + lead: value for tick, value in points if tick <= original_end}
        shifted[0] = points[0][1]
        last = next(value for tick, value in reversed(points) if tick <= original_end)
        shifted[original_end + lead + tail] = last
        song.controls[name] = sorted(shifted.items())
    song.total_ticks = original_end + lead + tail
    song.duration_s = song.total_ticks * 60 / song.resolution / song.bpm
    return song, {"mode": "connected-v2", "preroll_ms": PREROLL_MS, "release_ms": RELEASE_MS,
        "dynamics": "continuous stress envelope; no per-syllable gate",
        "expression": "accent/decay/bend=0; original note Opening; no native vibrato",
        "pitch": pitch}
