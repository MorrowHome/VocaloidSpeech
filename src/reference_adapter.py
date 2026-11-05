"""Use the supplied VocaloidTTS rule frontend with our pure-code native backend.

No app, GUI bridge, VSQX writer or editor code is imported or invoked.
"""

from dataclasses import asdict
import json
from pathlib import Path

from pypinyin import load_phrases_dict
from pypinyin.contrib.tone_convert import to_tone

from mandarin_frontend import normalize_text, is_han
from mandarin_phonemes import phonemes
from mandarin_prosody import SpeechOptions
from native_engine import FixedScore
from reference_rules.prosody import compose, VoiceOptions

ROOT = Path(__file__).resolve().parents[1]
CONTROL_NAMES = {"S": "PBS", "P": "PIT", "DYN": "DYN", "BRE": "BRE", "BRI": "BRI", "CLE": "CLE", "POR": "POR"}


def build_reference_plan(text: str, options: SpeechOptions, lexicon_path: Path | None = None):
    options.validate()
    normalized, warnings = normalize_text(text)
    lexicon = json.loads((ROOT / "data/mandarin_lexicon.json").read_text(encoding="utf-8"))
    if lexicon_path:
        lexicon.update(json.loads(lexicon_path.read_text(encoding="utf-8")))
    for word, readings in lexicon.items():
        if len(word) != len(readings):
            raise ValueError(f"Lexicon reading count mismatch: {word}")
    load_phrases_dict({word: [[to_tone(reading)] for reading in readings] for word, readings in lexicon.items()})
    anchor = round(options.pitch_midi)
    voice = VoiceOptions(pitch=anchor, tone2_pitch=anchor - 1, tone3_pitch=anchor - 3,
        tone4_pitch=anchor - 2, tone5_pitch=anchor - 3, rate=options.rate,
        tone_strength=1.35 * options.tone_strength, pause_scale=options.pause_scale)
    song = compose(normalized, voice)
    expected = "".join(ch for ch in normalized if is_han(ch))
    actual = "".join(note.syl.text for note in song.notes)
    if actual != expected:
        raise ValueError("Reference G2P omitted or reordered characters; supply a pronunciation dictionary")
    for note in song.notes:
        phonemes(note.syl.pinyin)  # Reject unsupported readings, not the reference's ah fallback.
    chunks, start = [], 0
    while start < len(song.notes):
        end = min(start + 80, len(song.notes))
        if end < len(song.notes):
            boundaries = [i + 1 for i in range(start, end) if song.notes[i].syl.pause_after_ms >= 120]
            if boundaries:
                end = boundaries[-1]
        selected = song.notes[start:end]
        origin = selected[0].start
        end_tick = song.notes[end].start if end < len(song.notes) else song.total_ticks + 300
        preroll = 34
        duration = end_tick - origin + preroll + 32
        notes = []
        for note in selected:
            stress, energy = note.syl.stress, song.options.energy
            expression = {"accent": int(max(30, min(100, 38 + 42 * stress * energy))),
                "decay": 50, "bend_depth": 8, "bend_length": 0,
                "opening": 127 if note.syl.tone != 5 else 112,
                "rise_port": False, "fall_port": False}
            notes.append({"position": note.start - origin + preroll, "duration": note.dur,
                "number": note.midi, "lyric": note.lyric, "phonemes": note.phonemes,
                "velocity": note.velocity, "expression": expression})
        controls = []
        for source_name, target_name in CONTROL_NAMES.items():
            points = sorted(song.controls.get(source_name, []))
            carried = next((v for t, v in reversed(points) if t <= origin), points[0][1] if points else 0)
            values = {0: carried}
            values.update({t - origin + preroll: v for t, v in points if origin <= t < end_tick})
            controls.extend({"position": t, "controller": target_name, "value": v} for t, v in sorted(values.items()))
        score = {"duration": duration, "tempo": 12000, "speech_mode": True, "notes": notes, "controls": controls}
        FixedScore.from_dict(score)
        chunks.append({"score": score, "syllables": [asdict(note.syl) for note in selected],
            "planned_duration_seconds": duration / 960})
        start = end
    return {"schema": "vocaloid-speech/reference-rules-v1", "source_text": text,
        "normalized_text": normalized, "options": asdict(options), "warnings": warnings,
        "syllable_count": len(song.notes), "chunks": chunks,
        "method": "VocaloidTTS MIT rule frontend + native DSE, no GUI or VSQX",
        "reference_controller_adaptation": {"mapped": CONTROL_NAMES, "not_mapped": ["OPE", "GEN"]}}
