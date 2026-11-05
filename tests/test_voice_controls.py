from array import array
import io
import math
from pathlib import Path
import sys
import unittest
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))
from reference_synthesis import compose_reference, reference_settings
from reference_articulation import connected_song
from narration_engine import reference_volume_target, wave_with_gain
from narrate import parser_for_cli, prepare_arguments


def targets(song):
    points, index = [], 0
    pbs = song.controls["S"][0][1]
    for tick, value in song.controls["P"]:
        while index + 1 < len(song.notes) and song.notes[index + 1].start <= tick:
            index += 1
        points.append(song.notes[index].midi + value * pbs / 8192)
    return points


class VoiceControlTests(unittest.TestCase):
    def test_global_pitch_moves_all_tones_even_without_tone_one(self):
        song, _ = compose_reference("你好，你好吗？", overrides={"vibrato": 0})
        self.assertNotIn(1, [n.syl.tone for n in song.notes])
        base, _ = connected_song(song)
        raised, _ = connected_song(song, 5)
        self.assertEqual([n.start for n in base.notes], [n.start for n in raised.notes])
        for before, after in zip(targets(base), targets(raised)):
            self.assertAlmostEqual(after - before, 5, places=2)
        args = parser_for_cli().parse_args(["--text", "你好。", "--pitch-shift", "-5"])
        prepare_arguments(args)
        self.assertEqual(args.reference_options["pitch_shift"], -5)
        for invalid in (-13, 13, .5, True):
            with self.assertRaises(ValueError):
                reference_settings(overrides={"pitch_shift": invalid})

    def test_intonation_range_and_vibrato_are_responsive_without_changing_text(self):
        narrow, _ = compose_reference("天气真好。", overrides={"tone_strength": .3, "vibrato": 0})
        wide, _ = compose_reference("天气真好。", overrides={"tone_strength": 2, "vibrato": 0})
        a, _ = connected_song(narrow)
        b, info = connected_song(wide)
        ap, bp = targets(a), targets(b)
        self.assertGreater(max(bp) - min(bp), (max(ap) - min(ap)) * 1.5)
        self.assertEqual([n.phonemes for n in a.notes], [n.phonemes for n in b.notes])
        self.assertLessEqual(info["pitch"]["render_pbs"], 24)
        still, _ = compose_reference("妈。", overrides={"vibrato": 0})
        moving, _ = compose_reference("妈。", overrides={"vibrato": 100})
        c, _ = connected_song(still)
        d, _ = connected_song(moving)
        self.assertGreater(max(abs(x - y) for x, y in zip(targets(c), targets(d))), .25)

    def test_energy_survives_volume_matching_and_legacy_mode_stays_compatible(self):
        source = io.BytesIO()
        with wave.open(source, "wb") as wav:
            wav.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
            wav.writeframes(array("h", [1000, -1000] * 4410).tobytes())
        levels = []
        for energy in (.4, 1.8):
            _, plan = compose_reference("你好。", overrides={"energy": energy})
            target = reference_volume_target(plan)
            audio, _ = wave_with_gain(source.getvalue(), target_rms_dbfs=target)
            with wave.open(io.BytesIO(audio), "rb") as wav:
                samples = array("h", wav.readframes(wav.getnframes()))
            measured = 20 * math.log10(math.sqrt(sum(v * v for v in samples) / len(samples)) / 32768)
            self.assertAlmostEqual(measured, target, delta=.02)
            levels.append(measured)
        self.assertGreater(levels[1] - levels[0], 12)
        _, legacy = compose_reference("你好。", overrides={"energy": .4, "articulation": "reference"})
        self.assertEqual(reference_volume_target(legacy), -24)


if __name__ == "__main__":
    unittest.main()
