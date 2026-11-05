"""Deterministic dictionary G2P and explicit Mandarin phonological rules.

Jieba is used with HMM=False. Pypinyin supplies dictionary readings, never audio.
All tone changes, prosodic boundaries and timing decisions are exposed in the plan.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import logging
from pathlib import Path
import re
import unicodedata

import jieba
import jieba.posseg
from pypinyin import lazy_pinyin, Style

from runtime_paths import resource_root
ROOT = resource_root()
DIGITS = "零一二三四五六七八九"
NUMERALS = set(DIGITS + "〇两十百千万亿兆")
LETTERS = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ", (
    "诶", "比", "西", "迪", "伊", "艾弗", "吉", "艾尺", "艾", "杰", "开", "艾勒", "艾姆",
    "恩", "欧", "皮", "丘", "阿尔", "艾丝", "踢", "优", "维", "达布留", "艾克斯", "歪", "贼",
)))
PUNCTUATION = {
    "，": (170, "comma"), "、": (120, "comma"), "。": (300, "statement"),
    "？": (340, "question"), "！": (300, "exclamation"), "；": (240, "semicolon"),
    "：": (200, "colon"), "…": (420, "ellipsis"), "\n": (360, "paragraph"),
    " ": (55, "space"), "—": (180, "comma"),
}
NEUTRAL_WORDS = set((
    "妈妈 爸爸 哥哥 姐姐 弟弟 妹妹 奶奶 爷爷 姥姥 姥爷 叔叔 舅舅 姑姑 婶婶 伯伯 婆婆 公公 "
    "宝宝 星星 谢谢 朋友 时候 东西 明白 便宜 舒服 漂亮 意思 故事 衣服 眼睛 嘴巴 耳朵 "
    "桌子 椅子 被子 枕头 石头 木头 馒头 包子 饺子 儿子 我们 你们 他们 她们 它们 咱们 "
    "什么 怎么 这么 那么 多么 一个 这个 那个 哪个 告诉 收拾 商量 清楚 事情 热闹 姑娘 "
    "萝卜 豆腐 玻璃 骨头 本子 房子 鞋子 袜子 帽子 裤子 裙子 影子 样子 法子 日子 面子"
).split())
PARTICLES = set("的了着吗呢吧嘛呀啊啦哇呗咯哟喽么")
REDUP_VERBS = set("看说想试听写问找等笑玩尝摸擦洗睡走坐站唱跳跑读画做弄聊")
ADVERBS = set("慢慢 轻轻 悄悄 静静 默默 偷偷 渐渐 缓缓 匆匆 高兴 认真 仔细 开心 伤心 温柔 大声 小声 用力 努力 安静 迅速 轻松 自然 平稳".split())
DE_COMPLEMENT_VERBS = set("跑说做睡写唱画玩吃喝走来去看听学飞游跳笑哭讲读洗擦长")
THIRD_TRIPLES = {"小老虎": (3, 2, 3), "展览馆": (2, 2, 3), "演讲稿": (2, 2, 3)}


def is_han(ch):
    n = ord(ch)
    return 0x3400 <= n <= 0x9FFF or 0xF900 <= n <= 0xFAFF or 0x20000 <= n <= 0x323AF


def integer_to_chinese(number: str) -> str:
    number = str(number)
    if len(number) > 16 or len(number) > 1 and number.startswith("0"):
        return "".join(DIGITS[int(ch)] for ch in number)
    n = int(number)
    if n == 0:
        return "零"
    def section(value):
        out, pending = "", False
        for divisor, unit in ((1000, "千"), (100, "百"), (10, "十"), (1, "")):
            digit, value = divmod(value, divisor)
            if digit:
                if pending:
                    out += "零"
                out += DIGITS[digit] + unit
                pending = False
            elif out and value:
                pending = True
        return out
    groups = []
    while n:
        n, part = divmod(n, 10000)
        groups.append(part)
    out, zero_group = "", False
    for i in range(len(groups) - 1, -1, -1):
        part = groups[i]
        if not part:
            zero_group = bool(out)
            continue
        if out and (zero_group or part < 1000):
            out += "零"
        out += section(part) + ("", "万", "亿", "兆")[i]
        zero_group = False
    return out[1:] if out.startswith("一十") else out


def number_to_chinese(value: str) -> str:
    sign = "负" if value.startswith("-") else "正" if value.startswith("+") else ""
    value = value.lstrip("+-")
    whole, dot, fraction = value.partition(".")
    return sign + integer_to_chinese(whole) + ("点" + "".join(DIGITS[int(ch)] for ch in fraction) if dot else "")


def normalize_text(text: str):
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Text is empty")
    if len(text) > 20000:
        raise ValueError("A single offline request supports at most 20000 input characters")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("−", "-").replace("﹣", "-")
    text = re.sub(r"([+-]?\d+(?:\.\d+)?)\s*(?:℃|°C)", lambda m: "摄氏" + number_to_chinese(m[1]) + "度", text)
    text = unicodedata.normalize("NFKC", text).replace("〇", "零")
    text = re.sub(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})", lambda m: "".join(DIGITS[int(x)] for x in m[1]) + "年" + integer_to_chinese(str(int(m[2]))) + "月" + integer_to_chinese(str(int(m[3]))) + "日", text)
    text = re.sub(r"(?<![\d:])(\d{1,2}):(\d{2})(?::(\d{2}))?(?![\d:])", lambda m: integer_to_chinese(m[1]) + "点" + (integer_to_chinese(str(int(m[2]))) + "分" if int(m[2]) else "整") + (integer_to_chinese(str(int(m[3]))) + "秒" if m[3] else ""), text)
    text = re.sub(r"(\d{4})(?=年)", lambda m: "".join(DIGITS[int(x)] for x in m[1]), text)
    text = re.sub(r"([+-]?\d+(?:\.\d+)?)\s*%", lambda m: "百分之" + number_to_chinese(m[1]), text)
    text = re.sub(r"[¥￥]([+-]?\d+(?:\.\d+)?)", lambda m: number_to_chinese(m[1]) + "元", text)
    text = re.sub(r"((?:电话|手机|编号|账号|序列号)[号码为是：: ]*)(\d{5,})", lambda m: m[1] + "".join(DIGITS[int(ch)] for ch in m[2]), text)
    text = re.sub(r"[+-]?\d+(?:\.\d+)?", lambda m: number_to_chinese(m[0]), text)
    text = re.sub(r"[A-Za-z]", lambda m: LETTERS[m[0].upper()], text)
    text = re.sub(r"\.{2,}", "…", text)
    text = text.translate(str.maketrans({",": "，", ".": "。", "?": "？", "!": "！", ";": "；", ":": "：", "-": "—", "~": "，"}))
    text = re.sub(r"[^\S\n]+", " ", text)
    warnings, out = [], []
    for ch in text:
        if is_han(ch) or ch in PUNCTUATION:
            out.append(ch)
        elif ch in "\"'“”‘’「」『』()（）[]【】《》〈〉":
            continue
        else:
            warnings.append(f"Skipped non-reading symbol U+{ord(ch):04X} {ch}")
    result = "".join(out).strip()
    if not any(is_han(ch) for ch in result):
        raise ValueError("No pronounceable text remains after normalization")
    return result, sorted(set(warnings))


@dataclass
class Syllable:
    char: str
    pinyin: str
    lexical_tone: int
    tone: int
    word: str
    word_id: int
    pos: str
    phrase: int
    normalized_index: int
    pause_ms: int = 0
    boundary: str = ""
    question_kind: str = ""
    third_form: str = ""
    rules: list[str] = field(default_factory=list)
    duration_ms: float = 0
    start_tick: int = 0
    duration_tick: int = 0


class MandarinFrontend:
    def __init__(self, lexicon_path: Path | None = None):
        jieba.setLogLevel(logging.ERROR)
        self.tokenizer = jieba.Tokenizer()
        self.pos = jieba.posseg.POSTokenizer(self.tokenizer)
        self.lexicon = json.loads((ROOT / "data/mandarin_lexicon.json").read_text(encoding="utf-8"))
        if lexicon_path:
            self.lexicon.update(json.loads(lexicon_path.read_text(encoding="utf-8")))
        for word, readings in self.lexicon.items():
            if not word or len(word) != len(readings) or not all(re.fullmatch(r"[a-züvê]+[1-5]", reading) for reading in readings):
                raise ValueError(f"Invalid pronunciation dictionary entry: {word}")
            self.tokenizer.add_word(word, freq=200000, tag="nr" if word in ("洛天依", "初音未来") else "n")
        self._lexicon_words = sorted(self.lexicon, key=len, reverse=True)

    def analyze(self, text):
        normalized, warnings = normalize_text(text)
        syllables, phrase, word_counter, buffer, begin = [], 0, 0, [], 0

        def flush():
            nonlocal buffer, phrase, word_counter
            if not buffer:
                return
            run = "".join(buffer)
            readings = lazy_pinyin(run, style=Style.TONE3, neutral_tone_with_five=True, tone_sandhi=False,
                errors=lambda unknown: ["?" for _ in unknown])
            if len(readings) != len(run):
                raise ValueError("G2P result is not aligned with input characters")
            covered = set()
            for index in range(len(run)):
                if index in covered:
                    continue
                for word in self._lexicon_words:
                    if run.startswith(word, index):
                        readings[index:index + len(word)] = self.lexicon[word]
                        covered.update(range(index, index + len(word)))
                        break
            word_data, offset = {}, 0
            for word, tag in self.pos.cut(run, HMM=False):
                for k in range(len(word)):
                    word_data[offset + k] = (word, word_counter, tag)
                offset += len(word)
                word_counter += 1
            local = []
            for index, (char, raw) in enumerate(zip(run, readings)):
                match = re.fullmatch(r"([a-züvê]+)([1-5])", raw)
                if not match:
                    raise ValueError(f"No dictionary reading for {char!r} at normalized index {begin + index}; supply --lexicon")
                py, tone = match[1], int(match[2])
                lexical = 1 if char == "一" else 4 if char == "不" else tone
                word, wid, tag = word_data[index]
                local.append(Syllable(char, py, lexical, lexical, word, wid, tag, phrase, begin + index))
            syllables.extend(local)
            phrase += 1
            buffer = []

        for index, char in enumerate(normalized):
            if is_han(char):
                if not buffer:
                    begin = index
                buffer.append(char)
            else:
                flush()
                pause, boundary = PUNCTUATION[char]
                if syllables and pause >= syllables[-1].pause_ms:
                    syllables[-1].pause_ms, syllables[-1].boundary = pause, boundary
        flush()
        if not syllables:
            raise ValueError("No pronounceable syllables")
        if not syllables[-1].boundary:
            syllables[-1].boundary, syllables[-1].pause_ms = "statement", 230
        # Insert small breath boundaries only between words, before tone sandhi.
        # Resolve phonology per final domain, never across a pause.
        domain_start = 0
        for i, syl in enumerate(syllables):
            if i - domain_start >= 13 and i + 1 < len(syllables) and syl.word_id != syllables[i + 1].word_id and not syl.pause_ms:
                syl.pause_ms, syl.boundary = 90, "breath"
            if syl.pause_ms or i == len(syllables) - 1:
                group = syllables[domain_start:i + 1]
                for item in group:
                    item.tone = item.lexical_tone
                    item.rules.clear()
                self._phonology(group, "".join(s.char for s in group))
                kind = ""
                if syl.boundary == "question":
                    clause = "".join(s.char for s in group)
                    kind = "wh" if any(word in clause for word in ("什么", "哪里", "哪儿", "怎么", "为什么", "多少", "谁", "几")) else "alternative" if "还是" in clause else "yes_no"
                for item in group:
                    item.phrase = domain_start
                    item.question_kind = kind
                domain_start = i + 1
        for i, syl in enumerate(syllables):
            if syl.tone == 3:
                syl.third_form = "full" if syl.pause_ms >= 120 or i == len(syllables) - 1 else "half"
        return normalized, syllables, warnings

    def _phonology(self, syls, text):
        digit_positions = set()
        for match in re.finditer(r"[零〇一二三四五六七八九]{2,}", text):
            digit_positions.update(range(match.start(), match.end()))
        for i, syl in enumerate(syls):
            previous = syls[i - 1] if i else None
            following = syls[i + 1] if i + 1 < len(syls) else None
            expected = {"的": "de", "了": "le", "着": "zhe", "吗": "ma", "呢": "ne", "吧": "ba", "么": "me"}
            neutral = (syl.char in PARTICLES and syl.pinyin == expected.get(syl.char, syl.pinyin)
                and (len(syl.word) == 1 or syl.lexical_tone == 5 or syl.pos.startswith(("u", "y", "e"))))
            if syl.word in NEUTRAL_WORDS and i and previous.word_id == syl.word_id:
                neutral = True
            if syl.char == "地" and i and (text[max(0, i - 2):i] in ADVERBS or syl.pos == "uv"):
                neutral, syl.pinyin = True, "de"
            if syl.char == "得" and previous and (previous.char in DE_COMPLEMENT_VERBS or syl.pos == "ud"):
                neutral, syl.pinyin = True, "de"
            if previous and previous.char == syl.char and syl.char in REDUP_VERBS:
                neutral = True
            if syl.lexical_tone == 5 or neutral:
                syl.tone = 5
                syl.rules.append("neutral")
            if (syl.char in ("一", "不") and previous and following and previous.char == following.char
                    and (syl.char == "不" or previous.char in REDUP_VERBS)):
                syl.tone = 5
                syl.rules.append("A-yi/bu-A")
            elif syl.char == "一" and following:
                numeral_one = (i in digit_positions or previous and (previous.char == "第"
                    or previous.char in NUMERALS and following.char not in set("十百千万亿兆")))
                if numeral_one:
                    syl.rules.append("ordinal/numeral-one")
                else:
                    following_tone = 4 if following.char == "个" else following.lexical_tone
                    if following_tone in (1, 2, 3, 4):
                        syl.tone = 2 if following_tone == 4 else 4
                        syl.rules.append("yi-sandhi")
            elif syl.char == "不" and following and following.lexical_tone == 4:
                syl.tone = 2
                syl.rules.append("bu-before-fourth")
        # First resolve lexical words, then the remaining adjacent third tones.
        for i in range(len(syls) - 1):
            if syls[i].tone == syls[i + 1].tone == 3 and syls[i].word_id == syls[i + 1].word_id:
                syls[i].tone = 2
                syls[i].rules.append("third-within-word")
        for start in range(len(syls)):
            for word, tones in THIRD_TRIPLES.items():
                group = syls[start:start + len(word)]
                if "".join(s.char for s in group) == word and all(s.lexical_tone == 3 for s in group):
                    for syl, tone in zip(group, tones):
                        syl.tone = tone
                        syl.rules.append("third-compound-grouping")
        for i in range(len(syls) - 1):
            if syls[i].tone != 3 or syls[i + 1].tone != 3:
                continue
            remaining = 0
            for syl in syls[i:]:
                if syl.lexical_tone != 3 or syl.tone == 5:
                    break
                remaining += 1
            if remaining >= 3 and syls[i].pos.startswith("r") and len(syls[i].word) == 1:
                syls[i].rules.append("third-pronoun-group-boundary")
                continue
            syls[i].tone = 2
            syls[i].rules.append("third-across-word")
