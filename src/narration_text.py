"""Text input, sentence boundaries and safe file names for the CLI batch tool."""

from pathlib import Path
import re

ENDINGS = set("。！？!?…")
CLOSERS = set('”’」』）》】\"\'')


def split_text(text: str, mode="sentence"):
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        raise ValueError("文稿为空")
    if len(text) > 20000:
        raise ValueError("每篇文稿最多支持 20000 个字符，请分成多个文件")
    if mode == "none":
        return [text]
    if mode == "paragraph":
        return [line.strip() for line in text.split("\n") if line.strip()]
    if mode != "sentence":
        raise ValueError("未知拆分方式")
    result, buffer = [], []
    i = 0
    while i < len(text):
        char = text[i]
        if char == "\n":
            if buffer:
                result.append("".join(buffer).strip())
                buffer = []
            i += 1
            continue
        buffer.append(char)
        decimal_dot = char == "." and i > 0 and i + 1 < len(text) and text[i - 1].isdigit() and text[i + 1].isdigit()
        if char in ENDINGS or char == "." and not decimal_dot:
            j = i + 1
            while j < len(text) and (text[j] in ENDINGS or text[j] == "." or text[j] in CLOSERS):
                buffer.append(text[j])
                j += 1
            result.append("".join(buffer).strip())
            buffer = []
            i = j
        else:
            i += 1
    if buffer:
        result.append("".join(buffer).strip())
    return [segment for segment in result if any(ch.isalnum() for ch in segment)]


def safe_label(text: str, limit=22):
    label = re.sub(r"[^\w\-\u3400-\u9fff]+", "_", text, flags=re.UNICODE).strip(" ._")
    return label[:limit].rstrip(" ._") or "旁白"


def read_text(path: Path, encoding="auto"):
    data = path.read_bytes()
    if encoding != "auto":
        return data.decode(encoding), encoding
    for candidate in ("utf-8-sig", "gb18030"):
        try:
            return data.decode(candidate), candidate
        except UnicodeDecodeError:
            pass
    raise ValueError(f"无法识别 {path.name} 的文字编码，请另存为 UTF-8")


def srt_time(frames: int, rate=44100):
    millis = round(frames * 1000 / rate)
    seconds, ms = divmod(millis, 1000)
    minutes, second = divmod(seconds, 60)
    hour, minute = divmod(minutes, 60)
    return f"{hour:02d}:{minute:02d}:{second:02d},{ms:03d}"


def make_srt(segments):
    return "\n\n".join(f"{i}\n{srt_time(s['start_frame'])} --> {srt_time(s['end_frame'])}\n{s['text']}"
        for i, s in enumerate(segments, 1)) + "\n"
