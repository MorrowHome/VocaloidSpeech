"""Check that optional articulation corrections are measured and bounded."""

import importlib.util
from pathlib import Path
import sys
import unittest

if importlib.util.find_spec("numpy") is None:
    raise unittest.SkipTest("Optional prosody research environment is required")

import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from consonant_timing import audible_attack, velocity_for_attack


class ConsonantTimingTests(unittest.TestCase):
    def signal(self, connected=True, silent_closure=False):
        sr = 16000
        t = np.arange(int(.6 * sr)) / sr
        wave = np.zeros(len(t))
        if connected:
            previous = (t >= .05) & (t < .25)
            wave[previous] = .2 * np.sin(2 * np.pi * 220 * t[previous])
        noise = (t >= .25) & (t < .35)
        if not silent_closure:
            wave[noise] = np.random.default_rng(19).normal(0, .05, np.count_nonzero(noise))
        vowel = (t >= .35) & (t < .55)
        wave[vowel] = .2 * np.sin(2 * np.pi * 220 * t[vowel])
        times = np.arange(0., .6, .005)
        voiced = ((times >= .05) & (times < .25)) if connected else np.zeros(len(times), dtype=bool)
        voiced |= (times >= .35) & (times < .55)
        return wave, sr, {"times": times, "voiced": voiced}

    def test_connected_previous_vowel_is_not_counted_as_a_consonant(self):
        wave, sr, track = self.signal()
        result = audible_attack(wave, sr, track, .35, .20, .55)
        self.assertIsNotNone(result)
        self.assertAlmostEqual(result["unvoiced_seconds"], .10, delta=.006)
        self.assertTrue(result["previous_voice_boundary"])

    def test_measurement_does_not_depend_on_listening_gain(self):
        wave, sr, track = self.signal(connected=False)
        a = audible_attack(wave, sr, track, .35, .20, .55)
        b = audible_attack(wave * .25, sr, track, .35, .20, .55)
        self.assertIsNotNone(a)
        self.assertEqual(a["attack_seconds"], b["attack_seconds"])
        self.assertEqual(a["unvoiced_seconds"], b["unvoiced_seconds"])

    def test_silence_and_continuous_voicing_are_not_invented_attacks(self):
        wave, sr, track = self.signal(silent_closure=True)
        self.assertIsNone(audible_attack(wave, sr, track, .35, .20, .55))
        track["voiced"][:] = True
        self.assertIsNone(audible_attack(wave, sr, track, .35, .20, .55))

    def curve(self, seconds=(.20, .15, .10, .075, .05)):
        return [{"velocity": v, "measurement": {"unvoiced_seconds": s}} for v, s in
            zip((32, 48, 64, 80, 96), seconds)]

    def test_calibration_delta_is_anchored_to_observed_context(self):
        # The actual phrase's 110 ms baseline differs from its isolated
        # calibration's 100 ms baseline. Correct that difference explicitly.
        result = velocity_for_attack(self.curve(), baseline_seconds=.11, target_seconds=.14)
        self.assertEqual(result["velocity"], 54)
        self.assertAlmostEqual(result["predicted_attack_seconds"], .14125)
        self.assertGreater(result["predicted_improvement_seconds"], .028)

    def test_weak_nonmonotonic_and_missing_curves_keep_the_baseline(self):
        curves = [[], self.curve((.10, .10, .10, .10, .10)),
            self.curve((.20, .10, .15, .075, .05)), self.curve()[:2]]
        for curve in curves:
            with self.subTest(curve=curve):
                result = velocity_for_attack(curve, baseline_seconds=.10, target_seconds=.16)
                self.assertEqual(result["velocity"], 64)

    def test_corrections_are_bounded_and_small_errors_are_untouched(self):
        result = velocity_for_attack(self.curve(), baseline_seconds=.10, target_seconds=.25)
        self.assertEqual(result["velocity"], 40)
        unchanged = velocity_for_attack(self.curve(), baseline_seconds=.10, target_seconds=.105)
        self.assertEqual(unchanged["velocity"], 64)
        invalid = velocity_for_attack(self.curve(), baseline_seconds=float("nan"), target_seconds=.15)
        self.assertEqual(invalid["velocity"], 64)


if __name__ == "__main__":
    unittest.main()
