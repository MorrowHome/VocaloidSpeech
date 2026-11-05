"""Focused checks for learned-frame timing and VOCALOID parameter conversion."""

from copy import deepcopy
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

if importlib.util.find_spec("numpy") is None:
    raise unittest.SkipTest("Use the optional requirements-fastspeech2.txt environment")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from fastspeech2_prosody import FastSpeech2Options, prediction_to_score, syllable_phones, text_tokens
from mandarin_frontend import MandarinFrontend
from native_engine import FixedScore


class DirectProsodyTests(unittest.TestCase):
    def prediction(self):
        return {"tokens": ["n", "i3", "sp", "h", "ao3"],
            "groups": [{"char": "你", "phonemes": "n i", "token_start": 0, "token_end": 2},
                {"char": "好", "phonemes": "x AU", "token_start": 3, "token_end": 5}],
            "duration_frames": [4, 6, 8, 4, 6], "pitch_normalized": [0, 0, 99, 1, 1],
            "energy_normalized": [0, 0, -99, 1, 1], "frame_seconds": .0125}

    def test_native_and_model_vowel_alphabets_stay_distinct(self):
        cases = [("shi", 4, ["sh", "iii4"]), ("zi", 3, ["z", "ii3"]),
            ("yuan", 2, ["van2"]), ("jue", 2, ["j", "ve2"]), ("gui", 3, ["g", "uei3"])]
        for pinyin, tone, expected in cases:
            with self.subTest(pinyin=pinyin):
                self.assertEqual(syllable_phones(SimpleNamespace(pinyin=pinyin, tone=tone, char="字")), expected)

    def test_frontend_uses_sandhi_but_has_no_fixed_pause_duration(self):
        frontend = MandarinFrontend()
        vocab = {phone: index for index, phone in enumerate(["n", "i2", "i3", "h", "ao3", "sp"])}
        _, connected, _, _ = text_tokens("你好。", frontend, vocab)
        self.assertEqual(connected, ["n", "i2", "h", "ao3"])
        _, separated, groups, _ = text_tokens("你，好。", frontend, vocab)
        self.assertEqual(separated, ["n", "i3", "sp", "h", "ao3"])
        self.assertEqual((groups[1]["token_start"], groups[1]["token_end"]), (3, 5))
        with self.assertRaisesRegex(ValueError, "no unknown/silence fallback"):
            text_tokens("你，好。", frontend, {"sp": 0})

    def test_model_frames_are_converted_once_and_sp_remains_a_gap(self):
        score, _ = prediction_to_score(self.prediction())
        parsed = FixedScore.from_dict(score)
        self.assertEqual([n.duration for n in parsed.notes], [120, 120])
        self.assertEqual(parsed.notes[1].position - parsed.notes[0].position - parsed.notes[0].duration, 96)
        self.assertEqual(parsed.duration, 720)

    def test_pitch_energy_follow_model_and_silence_targets_do_not_leak(self):
        score, mapping = prediction_to_score(self.prediction())
        pitch = [p["value"] for p in score["controls"] if p["controller"] == "PIT"]
        energy = [p["value"] for p in score["controls"] if p["controller"] == "DYN"]
        self.assertEqual((pitch[0], pitch[-1]), (0, round(3.5 / 12 * 8192)))
        self.assertEqual((energy[0], energy[-1]), (64, 72))
        self.assertFalse(mapping["tone_contour_rules_added"])

    def test_rate_scales_learned_timing_without_scaling_preroll(self):
        score, _ = prediction_to_score(self.prediction(), FastSpeech2Options(rate=2))
        self.assertEqual(score["notes"][0]["position"], 173)
        self.assertEqual(score["notes"][0]["duration"], 60)
        self.assertEqual(score["duration"], 552)

    def test_invalid_predictions_do_not_silently_clip_or_drop_syllables(self):
        for update in ({"duration_frames": [0, 0, 8, 4, 6]},
                       {"duration_frames": [4.5, 6, 8, 4, 6]},
                       {"pitch_normalized": [100, 100, 0, 100, 100]},
                       {"energy_normalized": [float("nan")] * 5},
                       {"frame_seconds": .5}):
            with self.subTest(update=update):
                value = deepcopy(self.prediction())
                value.update(update)
                with self.assertRaises(ValueError):
                    prediction_to_score(value)


if __name__ == "__main__":
    unittest.main()
