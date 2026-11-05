import hashlib
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from mandarin_prosody import SpeechOptions
from native_engine import FixedScore
from reference_adapter import build_reference_plan
from reference_rules.prosody import compose, VoiceOptions


class ReferenceAdapterTests(unittest.TestCase):
    def test_vendored_modules_equal_supplied_mit_source(self):
        for name in ("pinyin.py", "prosody.py"):
            original = ROOT / "ThirdParty/VocaloidTTS_src/vocaloidtts" / name
            vendored = ROOT / "src/reference_rules" / name
            self.assertEqual(hashlib.sha256(original.read_bytes()).digest(), hashlib.sha256(vendored.read_bytes()).digest())

    def test_note_pitches_durations_and_phonemes_match_reference(self):
        text = "你好，我想买一把雨伞。"
        plan = build_reference_plan(text, SpeechOptions(pitch_midi=67))
        source = compose(text, VoiceOptions())
        notes = plan["chunks"][0]["score"]["notes"]
        self.assertEqual([(n["number"], n["duration"], n["phonemes"], n["velocity"]) for n in notes],
            [(n.midi, n.dur, n.phonemes, n.velocity) for n in source.notes])
        self.assertEqual([n["position"] - 34 for n in notes], [n.start for n in source.notes])
        FixedScore.from_dict(plan["chunks"][0]["score"])

    def test_reference_pitch_controls_reach_native_score_unchanged(self):
        text = "你好，我们一起出去走走吧。"
        plan = build_reference_plan(text, SpeechOptions(pitch_midi=67))
        source = compose(text, VoiceOptions())
        points = [(p["position"] - 34, p["value"]) for p in plan["chunks"][0]["score"]["controls"]
            if p["controller"] == "PIT" and p["position"] >= 34]
        self.assertEqual(points, source.controls["P"])

    def test_long_reference_reading_keeps_all_notes(self):
        plan = build_reference_plan("今天天气很好，我们一起出去走走吧。" * 8, SpeechOptions(pitch_midi=67))
        self.assertGreater(len(plan["chunks"]), 1)
        self.assertEqual(sum(len(c["score"]["notes"]) for c in plan["chunks"]), plan["syllable_count"])
        for chunk in plan["chunks"]:
            FixedScore.from_dict(chunk["score"])

    def test_reference_cannot_silently_skip_unknown_han(self):
        with self.assertRaises(ValueError):
            build_reference_plan("你好\U00030000", SpeechOptions(pitch_midi=67))


if __name__ == "__main__":
    unittest.main()
