"""Sentence-derived Windows filenames and atomic, non-overwriting publication."""

import hashlib
from pathlib import Path
import re
import shutil
import uuid

REPLACEMENTS = str.maketrans({'<': '＜', '>': '＞', ':': '：', '"': '＂', '/': '／',
    '\\': '＼', '|': '｜', '?': '？', '*': '＊'})
RESERVED = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} | {f"{p}{i}" for p in ("COM", "LPT") for i in range(1, 10)}


def utf16_units(text):
    return len(text.encode("utf-16-le")) // 2


def truncate_units(text, maximum):
    result, used = [], 0
    for char in text:
        size = 2 if ord(char) > 0xffff else 1
        if used + size > maximum:
            break
        result.append(char)
        used += size
    return "".join(result)


def sentence_filename(text: str, directory: Path, used: set[str]):
    original = text.strip()
    stem = re.sub(r"[\x00-\x1f\x7f]", " ", original.translate(REPLACEMENTS)).strip(" ")
    if not stem or stem in (".", ".."):
        stem = "旁白"
    if stem.split(".", 1)[0].upper() in RESERVED:
        stem = "_" + stem
    # Stay inside both Windows' filename-component and traditional path limits,
    # because the native exporter does not promise extended-path support.
    budget = min(251, 248 - utf16_units(str(directory.resolve())) - 1 - 4)
    if budget < 20:
        raise ValueError("导出文件夹路径过长，请选择更靠近盘符的文件夹。")
    digest = hashlib.sha256(original.encode("utf-8")).hexdigest()[:8]
    def fit(base, allowance):
        return base if utf16_units(base) <= allowance else truncate_units(base, allowance - 9) + "_" + digest
    index = 1
    while True:
        suffix = "" if index == 1 else f"（{index}）"
        name = fit(stem, budget - utf16_units(suffix)) + suffix + ".wav"
        if name.casefold() not in used and not (directory / name).exists():
            used.add(name.casefold())
            return name
        index += 1


def publish_audio(source: Path, sentence: str, directory: Path, used: set[str]):
    """A failed job never replaces an existing file or publishes a partial WAV."""
    name = sentence_filename(sentence, directory, used)
    temporary = directory / (".vocaloidspeech-" + uuid.uuid4().hex + ".tmp")
    try:
        shutil.copyfile(source, temporary)
        while True:
            target = directory / name
            try:
                temporary.rename(target)  # Windows rename refuses an existing target.
                return target
            except FileExistsError:
                name = sentence_filename(sentence, directory, used)
    finally:
        temporary.unlink(missing_ok=True)
