from array import array
import json
from pathlib import Path
import sys
import tempfile
import unittest
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))
from mandarin_frontend import MandarinFrontend
from mandarin_prosody import build_speech_plan
from narrate import gather_documents, parser_for_cli, record_worker_failure
from narration_engine import copy_with_gain, merge_sentences
from narration_text import make_srt, read_text, safe_label, split_text


def write_test_wav(path, samples):
    # Deterministic PCM for testing file assembly only, never synthesis evidence.
    with wave.open(str(path), "wb") as wav:
        wav.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
        wav.writeframes(array("h", samples).tobytes())


class NarrationTests(unittest.TestCase):
    def test_sentence_boundaries_preserve_numbers_and_closing_quotes(self):
        self.assertEqual(split_text('她说：“气温是23.5℃。”真的？！\n下一句...结束。'),
            ['她说：“气温是23.5℃。”', '真的？！', '下一句...', '结束。'])
        self.assertEqual(split_text("！！！\n你好。\n\n再见"), ["你好。", "再见"])

    def test_alternative_split_and_empty_input(self):
        text = "第一句。第二句。\r\n\r\n第三句。"
        self.assertEqual(split_text(text, "paragraph"), ["第一句。第二句。", "第三句。"])
        self.assertEqual(len(split_text(text, "none")), 1)
        for bad in (" \n", "字" * 20001):
            with self.assertRaises(ValueError):
                split_text(bad)

    def test_text_encoding_and_file_batch_deduplication(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            a, b = folder / "01.TXT", folder / "02.txt"
            a.write_text("你好。", encoding="utf-8-sig")
            b.write_bytes("再见。".encode("gb18030"))
            (folder / "ignored.wav").write_bytes(b"ignored")
            self.assertEqual(read_text(a)[0], "你好。")
            self.assertEqual(read_text(b), ("再见。", "gb18030"))
            parser = parser_for_cli()
            docs = gather_documents(parser.parse_args(["--input-dir", str(folder)]))
            self.assertEqual([d["text"] for d in docs], ["你好。", "再见。"])
            docs = gather_documents(parser.parse_args([str(a), str(a), str(b)]))
            self.assertEqual(len(docs), 2)
            with self.assertRaises(ValueError):
                gather_documents(parser.parse_args([str(a), "--text", "冲突输入"]))

    def test_safe_label_cannot_create_subdirectories(self):
        self.assertEqual(safe_label('你好："世界"/\\<>|?*'), "你好_世界")
        self.assertEqual(safe_label("..."), "旁白")
        self.assertLessEqual(len(safe_label("字" * 100)), 22)

    def test_merge_preserves_pcm_and_srt_offsets_with_gap(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            a, b, target = folder / "a.wav", folder / "b.wav", folder / "combined.wav"
            write_test_wav(a, [100, -100] * 2205)
            write_test_wav(b, [200, -200] * 4410)
            segments = [{"file": str(a), "text": "第一句。"}, {"file": str(b), "text": "第二句。"}]
            result = merge_sentences(segments, target, 50)
            with wave.open(str(target), "rb") as wav:
                pcm = array("h", wav.readframes(wav.getnframes()))
                self.assertEqual(wav.getnframes(), 4410 + 2205 + 8820)
            self.assertEqual(pcm, array("h", [100, -100] * 2205 + [0] * 2205 + [200, -200] * 4410))
            self.assertEqual(result["frames"], 15435)
            self.assertEqual((segments[0]["start_frame"], segments[0]["end_frame"]), (0, 4410))
            self.assertIn("00:00:00,150 --> 00:00:00,350\n第二句。", make_srt(segments))

    def test_fixed_gain_and_raw_copy(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            source, matched, raw = (folder / name for name in ("a.wav", "matched.wav", "raw.wav"))
            samples = [100, -100] * 2205
            write_test_wav(source, samples)
            gain = copy_with_gain(source, matched, True)
            with wave.open(str(matched), "rb") as wav:
                scaled = array("h", wav.readframes(wav.getnframes()))
            self.assertGreater(gain, 0)
            self.assertEqual(len(scaled), len(samples))
            self.assertAlmostEqual(abs(scaled[0]), 32768 * 10 ** (-24 / 20), delta=1)
            copy_with_gain(source, raw, False)
            self.assertEqual(source.read_bytes(), raw.read_bytes())

    def test_reused_dictionary_retains_a_plan(self):
        text = "你好，我想买一把雨伞，不是一本书。"
        expected = build_speech_plan(text)
        frontend = MandarinFrontend()
        build_speech_plan("先读另一句话。", frontend=frontend)
        self.assertEqual(build_speech_plan(text, frontend=frontend), expected)

    def test_cancel_status_only_changes_own_active_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            path = folder / "batch.json"
            path.write_text(json.dumps({"run_id": "own", "status": "rendering"}), encoding="utf-8")
            record_worker_failure(folder, "other", "failed", "other worker")
            self.assertEqual(json.loads(path.read_text())["status"], "rendering")
            record_worker_failure(folder, "own", "cancelled", "Ctrl+C")
            self.assertEqual(json.loads(path.read_text())["status"], "cancelled")
            path.write_text(json.dumps({"run_id": "own", "status": "complete"}), encoding="utf-8")
            record_worker_failure(folder, "own", "failed", "late callback")
            self.assertEqual(json.loads(path.read_text())["status"], "complete")


if __name__ == "__main__":
    unittest.main()
