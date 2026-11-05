import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from mandarin_frontend import MandarinFrontend, normalize_text, integer_to_chinese
from mandarin_phonemes import phonemes
from mandarin_prosody import build_speech_plan, SpeechOptions, tone_offset
from native_engine import EngineError, FixedScore


class MandarinRuleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frontend = MandarinFrontend()

    def analyze(self, text):
        return self.frontend.analyze(text)[1]

    def tones(self, text):
        return [s.tone for s in self.analyze(text)]

    def test_four_lexical_tones(self):
        self.assertEqual(self.tones("妈，麻，马，骂。"), [1, 2, 3, 4])

    def test_third_tone_pair_and_boundary(self):
        self.assertEqual(self.tones("你好"), [2, 3])
        self.assertEqual(self.tones("你，好"), [3, 3])

    def test_three_third_grouping(self):
        self.assertEqual(self.tones("我很好"), [3, 2, 3])
        self.assertEqual(self.tones("展览馆"), [2, 2, 3])
        self.assertEqual(self.tones("小老虎"), [3, 2, 3])

    def test_yi_sandhi_and_ordinals(self):
        self.assertEqual(self.tones("一天"), [4, 1])
        self.assertEqual(self.tones("一件"), [2, 4])
        self.assertEqual(self.tones("第一"), [4, 1])
        self.assertEqual(self.tones("十一月"), [2, 1, 4])
        self.assertEqual(self.tones("一九八七")[0], 1)
        ones = [s for s in self.analyze("一千一百") if s.char == "一"]
        self.assertEqual([s.tone for s in ones], [4, 4])

    def test_bu_sandhi(self):
        self.assertEqual(self.tones("不对"), [2, 4])
        self.assertEqual(self.tones("不是"), [2, 4])
        self.assertEqual(self.tones("不好"), [4, 3])

    def test_reduplication_and_neutral_particles(self):
        self.assertEqual(self.tones("看一看"), [4, 5, 4])
        self.assertEqual(self.tones("看不看"), [4, 5, 4])
        self.assertEqual(self.tones("是不是"), [4, 5, 4])
        self.assertEqual(self.tones("要不要"), [4, 5, 4])
        self.assertEqual(self.tones("妈妈"), [1, 5])
        self.assertEqual(self.tones("你好吗"), [2, 3, 5])

    def test_de_and_di_and_liao(self):
        self.assertIn(("地", "de", 5), [(s.char, s.pinyin, s.tone) for s in self.analyze("慢慢地走")])
        self.assertIn(("地", "di", 4), [(s.char, s.pinyin, s.tone) for s in self.analyze("土地")])
        self.assertEqual(self.analyze("了解")[0].tone, 2)  # liao3 + jie3 -> liao2 jie3

    def test_dictionary_polyphones(self):
        self.assertEqual([s.pinyin for s in self.analyze("银行行长，重庆音乐")],
            ["yin", "hang", "hang", "zhang", "chong", "qing", "yin", "yue"])

    def test_half_third_and_full_third(self):
        self.assertEqual(self.analyze("每天买东西")[2].third_form, "half")
        self.assertEqual(self.analyze("我买。")[-1].third_form, "full")

    def test_question_kind(self):
        self.assertEqual(self.analyze("你准备好了吗？")[-1].question_kind, "yes_no")
        self.assertEqual(self.analyze("你在哪里？")[-1].question_kind, "wh")
        self.assertEqual(self.analyze("现在走还是再等？")[-1].question_kind, "alternative")

    def test_normalization(self):
        self.assertEqual(normalize_text("2026-11-05，15:05，85%，-3.5℃")[0],
            "二零二六年十一月五日，十五点五分，百分之八十五，摄氏负三点五度")
        self.assertEqual(integer_to_chinese("10000001"), "一千万零一")

    def test_unknown_han_and_phonemes_do_not_become_ah(self):
        with self.assertRaises(ValueError):
            self.analyze("\U00030000")
        with self.assertRaises(ValueError):
            phonemes("invalid")

    def test_retroflex_and_umlaut(self):
        self.assertEqual(phonemes("shi"), "s` i`")
        self.assertEqual(phonemes("si"), "s i\\")
        self.assertEqual(phonemes("yue"), "yE_r")
        self.assertEqual(phonemes("nv"), "n y")

    def test_contour_directions(self):
        for text, relation in (("麻", "rise"), ("骂", "fall")):
            syl = self.analyze(text)[0]
            begin, end = tone_offset(syl, .15), tone_offset(syl, .90)
            self.assertGreater(end, begin) if relation == "rise" else self.assertLess(end, begin)

    def test_plan_is_deterministic_and_native_bounded(self):
        text = "你好，我想买一把雨伞，不是一本书。"
        a, b = build_speech_plan(text), build_speech_plan(text)
        self.assertEqual(json.dumps(a, sort_keys=True), json.dumps(b, sort_keys=True))
        score = FixedScore.from_dict(a["chunks"][0]["score"])
        self.assertTrue(score.speech_mode)
        self.assertEqual(len({n.number for n in score.notes}), 1)
        self.assertGreater(len([p for p in score.controls if p.controller == "PIT"]), 100)

    def test_long_text_splits_without_losing_characters(self):
        plan = build_speech_plan("今天天气很好，我们一起出去走走吧。" * 10)
        self.assertGreater(len(plan["chunks"]), 1)
        self.assertEqual(sum(len(c["syllables"]) for c in plan["chunks"]), plan["syllable_count"])
        self.assertTrue(all(len(c["syllables"]) <= 80 for c in plan["chunks"]))

    def test_invalid_controller_rejected_before_native(self):
        data = json.loads((ROOT / "fixtures/two_ah.json").read_text(encoding="utf-8"))
        data["controls"] = [{"position": 0, "controller": "PIT", "value": 9000}]
        with self.assertRaises(EngineError):
            FixedScore.from_dict(data)

    def test_invalid_options(self):
        with self.assertRaises(ValueError):
            build_speech_plan("你好", SpeechOptions(rate=float("nan")))


if __name__ == "__main__":
    unittest.main()
