"""Small tests for the proof boundary, never a substitute for native synthesis."""

from array import array
import json
from pathlib import Path
import sys
import tempfile
import unittest
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from audio_evidence import inspect_pcm16
from native_engine import EngineError, FixedScore, NativeEngine


class ProofBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.wav = Path(self.temp.name) / "validator-only.wav"

    def tearDown(self):
        self.temp.cleanup()

    def write_wave(self, samples, channels=1):
        with wave.open(str(self.wav), "wb") as wav:
            wav.setparams((channels, 2, 44100, 0, "NONE", "not compressed"))
            wav.writeframes(array("h", samples).tobytes())

    def test_zero_pcm_cannot_pass(self):
        self.write_wave([0] * 8820)
        with self.assertRaisesRegex(ValueError, "silent"):
            inspect_pcm16(self.wav)

    def test_lsb_noise_cannot_pass_as_voice(self):
        self.write_wave([1, -1] * 4410)
        with self.assertRaisesRegex(ValueError, "silent"):
            inspect_pcm16(self.wav)

    def test_truncated_pcm_cannot_pass(self):
        self.write_wave([1000, -1000] * 4410)
        self.wav.write_bytes(self.wav.read_bytes()[:-2000])
        with self.assertRaisesRegex(ValueError, "truncated"):
            inspect_pcm16(self.wav)

    def test_raw_pcm_matches_validated_wav_payload(self):
        self.write_wave([1000, -1000] * 4410)
        raw = self.wav.with_suffix(".pcm")
        stats = inspect_pcm16(self.wav, raw)
        self.assertEqual(raw.read_bytes(), array("h", [1000, -1000] * 4410).tobytes())
        self.assertEqual(stats["frames"], 8820)

    def test_overlapping_notes_rejected_before_native_calls(self):
        data = json.loads((ROOT / "fixtures/two_ah.json").read_text(encoding="utf-8"))
        data["notes"][1]["position"] = 100
        with self.assertRaisesRegex(EngineError, "non-overlapping"):
            FixedScore.from_dict(data)

    def test_invalid_pitch_rejected_before_native_calls(self):
        data = json.loads((ROOT / "fixtures/two_ah.json").read_text(encoding="utf-8"))
        data["notes"][0]["number"] = 128
        with self.assertRaisesRegex(EngineError, "MIDI"):
            FixedScore.from_dict(data)

    def test_unknown_voice_cannot_fall_back(self):
        engine = NativeEngine.__new__(NativeEngine)
        engine.banks = [{"compID": "some-other-installed-voice"}]
        with self.assertRaisesRegex(EngineError, "no fallback"):
            engine.render_fixed("missing-requested-voice", self.wav, None)
        self.assertFalse(self.wav.exists())


if __name__ == "__main__":
    unittest.main()
