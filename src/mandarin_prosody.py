"""Rule contours in log F0 -> real native PBS/PIT/DYN events, no audio model."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import math
from pathlib import Path

from mandarin_frontend import MandarinFrontend
from mandarin_phonemes import phonemes
from native_engine import FixedScore

TICKS_PER_SECOND = 960  # 120 BPM, 480 PPQN
PBS = 12
SHAPES = {
    1: ((0, 2.7), (.35, 2.8), (1, 2.45)),
    2: ((0, -1.5), (.22, -1.8), (.5, -.7), (1, 2.65)),
    3: ((0, -1.6), (.35, -3.8), (.65, -4.1), (1, .6)),
    4: ((0, 3.0), (.16, 2.5), (.72, -2.6), (1, -4.2)),
}


@dataclass(frozen=True)
class SpeechOptions:
    rate: float = 1.0
    pitch_midi: float = 63.0
    tone_strength: float = 1.0
    pause_scale: float = 1.0

    def validate(self):
        for name, low, high in (("rate", .65, 1.5), ("pitch_midi", 56, 72),
                ("tone_strength", .5, 1.5), ("pause_scale", .5, 1.8)):
            value = getattr(self, name)
            if not math.isfinite(value) or not low <= value <= high:
                raise ValueError(f"{name} must be {low}..{high}")


def interpolate(points, position):
    if position <= points[0][0]:
        return points[0][1]
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if position <= x1:
            ratio = (position - x0) / (x1 - x0)
            # Smooth derivatives without flattening tone direction.
            ratio = ratio * ratio * (3 - 2 * ratio)
            return y0 + (y1 - y0) * ratio
    return points[-1][1]


def tone_offset(syl, progress, previous_tone=1, strength=1.0):
    if syl.tone == 5:
        target = {1: -1.7, 2: -.4, 3: 1.0, 4: -3.0, 5: -1.6}[previous_tone]
        return target - .45 * progress
    shape = SHAPES[syl.tone]
    if syl.tone == 3 and syl.third_form == "half":
        shape = ((0, -1.6), (.5, -3.8), (1, -3.65))
    return interpolate(shape, progress) * strength


def _assign_duration(syllables, options):
    for i, syl in enumerate(syllables):
        duration = 205 / options.rate
        duration *= {1: 1.0, 2: 1.05, 3: 1.10, 4: .91, 5: .66}[syl.tone]
        if syl.tone == 3 and syl.third_form == "full":
            duration *= 1.15
        if syl.pinyin == "er" and syl.tone == 5:
            duration *= .65
        if syl.pause_ms >= 120:
            duration *= 1.15
        if syl.boundary in ("statement", "question", "exclamation", "paragraph", "ellipsis"):
            duration *= 1.10
        if syl.pos.startswith(("n", "v", "a")) and (i + 1 == len(syllables) or syllables[i + 1].word_id != syl.word_id) and syl.tone != 5:
            duration *= 1.04
        if syl.pinyin.endswith(("ang", "eng", "ing", "ong")):
            duration *= 1.03
        syl.duration_ms = round(max(65, min(520, duration)), 2)


def _phrase_envelopes(syllables):
    groups = {}
    for syl in syllables:
        groups.setdefault(syl.phrase, []).append(syl)
    mapping = {}
    for group in groups.values():
        begin, last = group[0].start_tick, group[-1]
        end = last.start_tick + last.duration_tick
        mapping[group[0].phrase] = (begin, max(1, end - begin), last)
    return mapping


def _score_chunk(syllables, options):
    cursor = round(.035 * TICKS_PER_SECOND)
    notes = []
    note_midi = round(options.pitch_midi)
    for syl in syllables:
        syl.start_tick = cursor
        syl.duration_tick = max(45, round(syl.duration_ms * TICKS_PER_SECOND / 1000))
        notes.append({"position": cursor, "duration": syl.duration_tick, "number": note_midi,
            "lyric": syl.char, "phonemes": phonemes(syl.pinyin),
            "velocity": 72 if syl.pinyin.startswith(("s", "sh", "x", "f", "h")) else 76})
        cursor += syl.duration_tick + round(syl.pause_ms * options.pause_scale * TICKS_PER_SECOND / 1000)
    duration = cursor + 30
    envelopes = _phrase_envelopes(syllables)
    pitch, dynamics = {}, {0: 68}
    previous_end_pitch, previous_tone = None, 1
    previous_syl = None
    target_ranges = []
    for syl in syllables:
        begin, length, last = envelopes[syl.phrase]
        offsets = []
        tick_offsets = list(range(0, syl.duration_tick, 10))
        if tick_offsets[-1] != syl.duration_tick - 1:
            tick_offsets.append(syl.duration_tick - 1)
        for local_tick in tick_offsets:
            progress = local_tick / max(1, syl.duration_tick - 1)
            phrase_progress = (syl.start_tick + local_tick - begin) / length
            envelope = .45 - 1.2 * phrase_progress + .28 * math.sin(math.pi * phrase_progress)
            if last.boundary == "exclamation":
                envelope += .55
            if last.boundary == "question":
                lift = {"yes_no": 2.0, "alternative": .35, "wh": .1}.get(syl.question_kind, 1.0)
                envelope += lift * max(0.0, (phrase_progress - .62) / .38)
            absolute = options.pitch_midi + envelope + tone_offset(syl, progress, previous_tone, options.tone_strength)
            if previous_end_pitch is not None and previous_syl.pause_ms == 0 and local_tick < 28:
                blend = local_tick / 28
                blend = blend * blend * (3 - 2 * blend)
                absolute = previous_end_pitch * (1 - blend) + absolute * blend
            value = round((absolute - note_midi) * 8192 / PBS)
            if not -8192 <= value <= 8191:
                raise ValueError("Pitch contour exceeds native PBS; adjust pitch/range")
            pitch[syl.start_tick + local_tick] = value
            offsets.append(absolute)
        previous_end_pitch = absolute
        previous_tone, previous_syl = syl.tone, syl
        target_ranges.append({"char": syl.char, "tone": syl.tone, "min_midi": round(min(offsets), 3), "max_midi": round(max(offsets), 3)})
        level = 62 if syl.tone == 5 else 70
        if syl.pos.startswith(("n", "v", "a")) and syl.tone != 5:
            level += 2
        dynamics[syl.start_tick] = level
        dynamics[syl.start_tick + syl.duration_tick - 1] = level - (3 if syl.pause_ms else 1)
    pitch[0] = pitch[min(pitch)]
    pitch[duration - 1] = pitch[max(pitch)]
    controls = [{"position": 0, "controller": "PBS", "value": PBS}]
    for name, points in (("PIT", pitch), ("DYN", dynamics)):
        controls.extend({"position": tick, "controller": name, "value": value} for tick, value in sorted(points.items()))
    score = {"duration": duration, "tempo": 12000, "speech_mode": True, "notes": notes, "controls": controls}
    FixedScore.from_dict(score)  # Validate before anything reaches native code.
    return {"score": score, "syllables": [asdict(syl) for syl in syllables],
        "target_pitch_ranges": target_ranges, "planned_duration_seconds": duration / TICKS_PER_SECOND}


def build_speech_plan(text: str, options: SpeechOptions | None = None, lexicon_path: Path | None = None,
        frontend: MandarinFrontend | None = None):
    options = options or SpeechOptions()
    options.validate()
    normalized, syllables, warnings = (frontend or MandarinFrontend(lexicon_path)).analyze(text)
    _assign_duration(syllables, options)
    chunks, start, last_break = [], 0, None
    for i, syl in enumerate(syllables):
        if syl.pause_ms >= 120:
            last_break = i + 1
        if i - start + 1 >= 80:
            end = last_break if last_break is not None and last_break > start else i + 1
            if end == i + 1 and not syl.pause_ms:
                syl.pause_ms, syl.boundary = 100, "chunk"
            chunks.append(syllables[start:end])
            start, last_break = end, None
    if start < len(syllables):
        chunks.append(syllables[start:])
    return {
        "schema": "vocaloid-speech/rules-v1", "source_text": text, "normalized_text": normalized,
        "options": asdict(options), "warnings": warnings, "syllable_count": len(syllables),
        "method": "dictionary G2P + deterministic Mandarin rules + native VOCALOID DSE",
        "chunks": [_score_chunk(chunk, options) for chunk in chunks],
    }
