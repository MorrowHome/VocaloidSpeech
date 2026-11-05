"""Check the continuous-F0 path's timing, phonation and calibration risks."""

from copy import deepcopy
import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

if importlib.util.find_spec("numpy") is None or importlib.util.find_spec("parselmouth") is None:
    raise unittest.SkipTest("Optional prosody research environment is required")

import numpy as np
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from prosody_transfer import pitch_fidelity, pitch_track, transfer_score


class ProsodyTransferTests(unittest.TestCase):
    def test_english_reference_is_blocked_before_framework_or_weights_load(self):
        from emotive_teacher import EmotiveTeacher
        with patch.dict(sys.modules, {"torch": None}):
            with self.assertRaisesRegex(ValueError, "English-reference cross-language Mandarin is disabled"):
                EmotiveTeacher(Path("not-a-real-model-directory"))

    def inputs(self, pause="sp", gap=8):
        prediction = {"tokens": ["n", "i3", pause, "h", "ao3"],
            "groups": [{"char": "你", "phonemes": "n i", "token_start": 0, "token_end": 2},
                {"char": "好", "phonemes": "x AU", "token_start": 3, "token_end": 5}],
            "duration_frames": [4, 6, gap, 4, 6], "frame_seconds": .0125}
        times = np.arange(.02, .35, .005)
        track = {"times": times, "midi": np.linspace(60, 66, len(times)),
            "voiced": np.ones(len(times), dtype=bool), "sample_rate": 16000}
        return prediction, np.full(8000, .1), track

    def score(self, values, **kwargs):
        return transfer_score(*values, pitch_shift=0,
            calibration={"pitch_bias_cents": 0., "dyn_db_per_unit": .2}, **kwargs)

    def test_vowel_anchor_preserves_hard_pause_and_does_not_cut_first_consonant(self):
        score, _ = self.score(self.inputs())
        self.assertEqual([n["position"] for n in score["notes"]], [288, 504])
        self.assertEqual([n["duration"] for n in score["notes"]], [72, 72])
        self.assertEqual(score["duration"], 816)

    def test_soft_word_boundaries_connect_but_punctuation_stays_separate(self):
        connected, _ = self.score(self.inputs("sp1", 0))
        separated, _ = self.score(self.inputs("sp3", 0))
        self.assertEqual(connected["notes"][0]["duration"], 120)
        self.assertEqual(separated["notes"][0]["duration"], 72)

    def test_reference_energy_is_shared_across_emotions(self):
        values = self.inputs()
        neutral, meta = self.score(values)
        stronger = (values[0], values[1] * 1.25, values[2])
        loud, _ = self.score(stronger, energy_reference_dbfs=meta["energy_reference_dbfs"])
        n = [p["value"] for p in neutral["controls"] if p["controller"] == "DYN"]
        l = [p["value"] for p in loud["controls"] if p["controller"] == "DYN"]
        self.assertEqual(set(n), {64})
        self.assertGreater(min(l), 64)

    def test_tracking_measures_hz_and_timestamps_correctly(self):
        t = np.arange(16000) / 16000
        samples = .2 * np.sin(2 * np.pi * 220 * t) + .05 * np.sin(2 * np.pi * 440 * t)
        track = pitch_track(samples, 16000)
        cents = 1200 * np.log2(track["hz"][track["voiced"]] / 220)
        self.assertLess(float(np.median(np.abs(cents))), 2)
        self.assertAlmostEqual(float(np.median(np.diff(track["times"]))), .005)

    def test_fidelity_compares_absolute_pitch_on_correct_time_axis(self):
        _, _, reference = self.inputs()
        actual = deepcopy(reference)
        actual["times"] = reference["times"] + .25
        actual["midi"] = reference["midi"] + 3
        metrics = pitch_fidelity(actual, reference, pitch_shift=3, lead_seconds=.25)
        self.assertLess(metrics["median_absolute_cents"], 1e-8)
        self.assertGreater(metrics["pitch_correlation"], .999999)

    def test_missing_f0_and_out_of_range_curves_are_rejected(self):
        values = self.inputs()
        missing = deepcopy(values[2])
        missing["voiced"][:] = False
        with self.assertRaisesRegex(ValueError, "Insufficient"):
            self.score((values[0], values[1], missing))
        extreme = deepcopy(values[2])
        extreme["midi"] += 100
        with self.assertRaisesRegex(ValueError, "pitch range"):
            self.score((values[0], values[1], extreme))


if __name__ == "__main__":
    unittest.main()
