import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from desktop_export import publish_audio, sentence_filename, utf16_units


class DesktopExportTests(unittest.TestCase):
    def test_sentence_text_is_filename_without_index_or_shortening(self):
        with tempfile.TemporaryDirectory() as directory:
            sentence = "窗外的风轻轻吹过，树叶慢慢落下。"
            self.assertEqual(sentence_filename(sentence, Path(directory), set()), sentence + ".wav")

    def test_illegal_windows_characters_and_reserved_devices(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            name = sentence_filename('现在15:05，你准备好了吗?', folder, set())
            self.assertEqual(name, "现在15：05，你准备好了吗？.wav")
            self.assertEqual(sentence_filename("CON", folder, set()), "_CON.wav")
            self.assertEqual(sentence_filename('A/B\\C|D*E"F<G>', folder, set()), "A／B＼C｜D＊E＂F＜G＞.wav")

    def test_duplicate_case_and_existing_files_are_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder / "你好。.wav").write_bytes(b"existing")
            used = set()
            self.assertEqual(sentence_filename("你好。", folder, used), "你好。（2）.wav")
            self.assertEqual(sentence_filename("你好。", folder, used), "你好。（3）.wav")
            sentence_filename("Test", folder, used)
            self.assertEqual(sentence_filename("test", folder, used), "test（2）.wav")

    def test_long_sentences_are_unicode_safe_and_still_unique(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            a = sentence_filename("字😀" * 150 + "甲", folder, set())
            b = sentence_filename("字😀" * 150 + "乙", folder, set())
            self.assertNotEqual(a, b)
            self.assertLessEqual(utf16_units(str(folder / a)), 248)
            a.encode("utf-16-le")

    def test_atomic_publication_never_overwrites_previous_export(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            source = folder / "source.wav"
            source.write_bytes(b"new audio")
            (folder / "你好。.wav").write_bytes(b"old audio")
            target = publish_audio(source, "你好。", folder, set())
            self.assertEqual(target.name, "你好。（2）.wav")
            self.assertEqual((folder / "你好。.wav").read_bytes(), b"old audio")
            self.assertEqual(target.read_bytes(), b"new audio")
            self.assertEqual(list(folder.glob(".vocaloidspeech-*.tmp")), [])


if __name__ == "__main__":
    unittest.main()
