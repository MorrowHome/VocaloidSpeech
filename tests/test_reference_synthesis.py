from dataclasses import asdict
import hashlib
from pathlib import Path
import sys
import tempfile
import json
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))
from reference_synthesis import compose_reference, reference_settings, write_native_score, CC_IDS
from reference_rules.prosody import STYLE_PRESETS, VoiceOptions, compose
from reference_rules.vsqx import write_vsqx
from reference_rules.voicebank import Voicebank
from mandarin_frontend import normalize_text
from narrate import parser_for_cli, prepare_arguments


class FullReferenceTests(unittest.TestCase):
    def test_unmodified_reference_frontend_and_writer(self):
        for name in ("pinyin.py", "prosody.py", "vsqx.py"):
            self.assertEqual(hashlib.sha256((ROOT / "src/reference_rules" / name).read_bytes()).digest(),
                hashlib.sha256((ROOT / "ThirdParty/VocaloidTTS_src/vocaloidtts" / name).read_bytes()).digest())

    def test_every_preset_and_override_retains_source_options(self):
        for style in STYLE_PRESETS:
            options, _ = reference_settings(style)
            self.assertEqual(asdict(options), asdict(VoiceOptions(style=style).apply_style()))
        options, composition = reference_settings("soft", {"rate": .95, "pitch": 69, "tone2_pitch": 63,
            "tone3_pitch": 61, "tone4_pitch": 65, "tone5_pitch": 60, "tone_strength": 1.7,
            "energy": 1.6, "pause_scale": 1.4, "breath": 37, "vibrato": 9, "seed": 23,
            "pbs": 10, "flat_notes": False, "bpm": 90, "resolution": 960, "numerator": 3, "denominator": 8})
        self.assertEqual((options.tone2_pitch, options.breath, options.seed), (63, 37, 23))
        self.assertEqual((composition["bpm"], composition["resolution"], composition["numerator"]), (90, 960, 3))
        with self.assertRaises(ValueError):
            reference_settings(overrides={"energy": float("nan")})
        with self.assertRaises(ValueError):
            reference_settings(overrides={"typo": 1})

    def test_complete_notes_and_controllers_equal_source(self):
        text = "你好，我是洛天依。"
        song, plan = compose_reference(text)
        original = compose(text, VoiceOptions().apply_style())
        self.assertEqual(plan["controls"], original.controls)
        self.assertEqual([(n.start, n.dur, n.midi, n.velocity) for n in song.notes],
            [(n.start, n.dur, n.midi, n.velocity) for n in original.notes])

    def test_native_transport_changes_only_control_id_names(self):
        song, _ = compose_reference("你好，你准备好了吗？", "sweet")
        bank = {"compID": "BK8H76TAEHXWSKDB", "name": "LuoTianyi_V4_Meng"}
        with tempfile.TemporaryDirectory() as directory:
            original, native = Path(directory) / "original.vsqx", Path(directory) / "native.vsqx"
            write_vsqx(song, str(original), Voicebank(bank["compID"], bank["name"], bank["name"]))
            write_native_score(song, bank, native)
            a, b = ET.parse(original), ET.parse(native)
            source = [(v.get("id"), v.text) for v in a.findall(".//{*}cc/{*}v")]
            mapped = [(v.get("id"), v.text) for v in b.findall(".//{*}cc/{*}v")]
            self.assertEqual(mapped, [(CC_IDS.get(k, k), v) for k, v in source])
            self.assertEqual([ET.tostring(n) for n in a.findall(".//{*}note")], [ET.tostring(n) for n in b.findall(".//{*}note")])

    def test_pinyin_mode_preserves_explicit_phoneme_override(self):
        song, _ = compose_reference("ni3|n_i hao3 shi4 jie4", overrides={"input_mode": "pinyin"})
        self.assertEqual(len(song.notes), 4)
        self.assertEqual(song.notes[0].phonemes, "n i")
        self.assertEqual([n.syl.tone for n in song.notes[:2]], [3, 3])

    def test_nondefault_tick_resolution_preserves_real_time(self):
        song, _ = compose_reference("你好。", overrides={"bpm": 90, "resolution": 960})
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "native.vsqx"
            write_native_score(song, {"compID": "BK8H76TAEHXWSKDB", "name": "Meng"}, path)
            tree = ET.parse(path)
            durations = [int(n.find("{*}dur").text) for n in tree.findall(".//{*}note")]
            self.assertEqual(durations, [round(n.dur / 2) for n in song.notes])
            self.assertEqual(tree.find(".//{*}resolution").text, "480")
            self.assertEqual(tree.find(".//{*}tempo/{*}v").text, "9000")

    def test_unknown_han_is_not_silently_dropped(self):
        with self.assertRaises(ValueError):
            compose_reference("你好\U00030000")
        self.assertEqual(normalize_text("现在是15:05，稍后再见。")[0], "现在是十五点五分，稍后再见。")

    def test_roleplay_json_and_cli_override_precedence(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "turn.json"
            path.write_text(json.dumps({"text": "别着急，我会陪着你。", "voice": "v4-meng", "style": "soft",
                "options": {"breath": 39, "vibrato": 5, "rate": .9}}), encoding="utf-8")
            args = parser_for_cli().parse_args(["--request-json", str(path), "--breath", "31"])
            prepare_arguments(args)
            self.assertEqual(args.reference_options["style"], "soft")
            self.assertEqual(args.reference_options["breath"], 31)
            self.assertEqual(args.reference_options["vibrato"], 5)
            self.assertEqual(args.reference_options["rate"], .9)
            self.assertEqual(args.text, "别着急，我会陪着你。")


if __name__ == "__main__":
    unittest.main()
