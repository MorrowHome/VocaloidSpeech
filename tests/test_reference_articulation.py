from copy import deepcopy
from pathlib import Path
import sys
import unittest
import tempfile
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from reference_articulation import connected_song
from reference_synthesis import compose_reference, write_native_score, reference_settings


class ArticulationTests(unittest.TestCase):
    def test_connected_boundaries_are_not_gated_and_punctuation_is_preserved(self):
        original, _ = compose_reference("妈妈的朋友说，今天的世界真不错。")
        snapshot = deepcopy(original)
        adapted, info = connected_song(original)
        self.assertEqual(original, snapshot)
        lead = round(original.resolution * original.bpm * .180 / 60)
        for previous, current, a_previous, a_current in zip(original.notes, original.notes[1:], adapted.notes, adapted.notes[1:]):
            self.assertEqual(current.start - previous.start - previous.dur,
                a_current.start - a_previous.start - a_previous.dur)
            if previous.start + previous.dur == current.start:
                self.assertTrue(all(value >= 48 for t, value in adapted.controls["DYN"]
                    if abs(t - a_current.start) <= 15))
        self.assertEqual(adapted.notes[0].start, original.notes[0].start + lead)
        self.assertGreater(adapted.total_ticks, adapted.notes[-1].start + adapted.notes[-1].dur)

    def test_pitch_targets_survive_rebasing_and_explicit_nonflat_is_retained(self):
        original, _ = compose_reference("你好，我想买一把雨伞，不是一本书。")
        adapted, info = connected_song(original)
        self.assertTrue(info["pitch"]["rebased"])
        self.assertLess(info["pitch"]["max_target_error_cents"], .2)
        self.assertEqual(len({n.midi for n in adapted.notes}), 1)
        original.options.flat_notes = False
        nonflat, info = connected_song(original)
        self.assertFalse(info["pitch"]["rebased"])
        self.assertEqual([n.midi for n in nonflat.notes], [n.midi for n in original.notes])

    def test_native_nondefault_resolution_has_preroll_and_speech_expressions(self):
        song, _ = compose_reference("你好。", overrides={"bpm": 90, "resolution": 960})
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "native.vsqx"
            report = {}
            write_native_score(song, {"compID": "BK8H76TAEHXWSKDB", "name": "Meng"}, path,
                articulation="connected", report=report)
            tree = ET.parse(path)
            self.assertEqual(int(tree.find(".//{*}note/{*}t").text), round(.180 * 480 * 90 / 60))
            for style in tree.findall(".//{*}note/{*}nStyle"):
                values = {v.get("id"): int(v.text) for v in style.findall("{*}v")}
                self.assertEqual((values["accent"], values["decay"], values["bendDep"], values["bendLen"]), (0, 0, 0, 0))
            self.assertEqual(report["mode"], "connected-v2")
        with self.assertRaises(ValueError):
            reference_settings(overrides={"articulation": "typo"})


if __name__ == "__main__":
    unittest.main()
