"""Unmodified VocaloidTTS frontend + native import, with complete source options."""

from dataclasses import asdict
import math
import json
from pathlib import Path
import xml.etree.ElementTree as ET
from copy import deepcopy

from mandarin_frontend import normalize_text, is_han
from mandarin_phonemes import phonemes
from reference_rules.prosody import STYLE_PRESETS, VoiceOptions, compose
from reference_rules.pinyin import normalize_text as source_normalize
from reference_rules.vsqx import write_vsqx
from reference_rules.voicebank import Voicebank

COMPOSITION_DEFAULTS = {"bpm": 120., "resolution": 480, "numerator": 4, "denominator": 4,
    "input_mode": "chinese", "normalization": "enhanced", "articulation": "connected", "pitch_shift": 0}
CC_IDS = {"DYN": "D", "BRE": "B", "BRI": "R", "CLE": "C", "OPE": "O", "GEN": "G", "POR": "T"}


def reference_settings(style="read", overrides=None):
    if style not in STYLE_PRESETS:
        raise ValueError(f"Unknown reference style: {style}")
    options = VoiceOptions(style=style).apply_style()
    composition = dict(COMPOSITION_DEFAULTS)
    values = dict(overrides or {})
    if "style" in values:
        if values["style"] != style:
            return reference_settings(values.pop("style"), values)
        values.pop("style")
    for key, value in values.items():
        if value is None:
            continue
        if key in composition:
            composition[key] = value
        elif key in asdict(options):
            setattr(options, key, value)
        else:
            raise ValueError(f"Unknown synthesis parameter: {key}")
    for key, value in {**asdict(options), **composition}.items():
        if isinstance(value, (int, float)) and not isinstance(value, bool) and not math.isfinite(value):
            raise ValueError(f"Non-finite synthesis parameter: {key}")
    if composition["input_mode"] not in ("chinese", "pinyin") or composition["normalization"] not in ("enhanced", "reference"):
        raise ValueError("Unsupported input mode or normalization")
    if composition["articulation"] not in ("connected", "reference"):
        raise ValueError("articulation must be connected/reference")
    if not isinstance(options.flat_notes, bool):
        raise ValueError("flat_notes must be a JSON boolean")
    if type(composition["pitch_shift"]) is not int or not -12 <= composition["pitch_shift"] <= 12:
        raise ValueError("pitch_shift must be an integer in -12..12 semitones")
    limits = {"rate": (.6, 1.6), "tone_strength": (.3, 2), "pause_scale": (.3, 1.8),
        "energy": (.4, 1.8), "breath": (0, 100), "vibrato": (0, 100), "pbs": (1, 12),
        **{key: (36, 84) for key in ("pitch", "tone2_pitch", "tone3_pitch", "tone4_pitch", "tone5_pitch")}}
    for key, (low, high) in limits.items():
        value = getattr(options, key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
            raise ValueError(f"{key} must be {low}..{high}")
    for key, (low, high) in {"bpm": (30, 300), "resolution": (96, 1920), "numerator": (1, 16)}.items():
        value = composition[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
            raise ValueError(f"{key} must be {low}..{high}")
    if composition["denominator"] not in (2, 4, 8, 16):
        raise ValueError("denominator must be 2/4/8/16")
    options.seed = int(options.seed)
    return options, composition


def compose_reference(text, style="read", overrides=None, lexicon_path=None):
    if not isinstance(text, str) or not text.strip() or len(text) > 20000:
        raise ValueError("文本为空或超过 20000 个字符。")
    options, settings = reference_settings(style, overrides)
    if lexicon_path:
        from pypinyin import load_phrases_dict
        from pypinyin.contrib.tone_convert import to_tone
        lexicon = json.loads(Path(lexicon_path).read_text(encoding="utf-8-sig"))
        if not isinstance(lexicon, dict) or any(not isinstance(word, str) or len(word) != len(readings) for word, readings in lexicon.items()):
            raise ValueError("Invalid pronunciation dictionary")
        load_phrases_dict({word: [[to_tone(reading)] for reading in readings] for word, readings in lexicon.items()})
    warnings = []
    prepared = text
    if settings["input_mode"] == "chinese" and settings["normalization"] == "enhanced":
        prepared, warnings = normalize_text(text)
    song = compose(prepared, options, **{key: value for key, value in settings.items() if key not in ("normalization", "articulation", "pitch_shift")})
    if not song.notes:
        raise ValueError("参考规则没有生成可朗读的音节。")
    if settings["input_mode"] == "chinese":
        expected = "".join(ch for ch in source_normalize(prepared) if is_han(ch) or ch.isascii() and ch.isalpha())
        actual = "".join(note.syl.text for note in song.notes)
        if actual != expected:
            raise ValueError("参考规则遗漏了无法识别的文字，请改用拼音输入或补充读音。")
        for note in song.notes:
            phonemes(note.syl.pinyin)
    return song, {"schema": "vocaloid-speech/source-reference-v1", "source_text": text,
        "normalized_text": prepared, "voice_options": asdict(song.options), "composition": settings,
        "warnings": warnings, "syllable_count": len(song.notes), "source_duration_seconds": song.duration_s,
        "notes": [{"start": n.start, "duration": n.dur, "midi": n.midi, "lyric": n.lyric,
            "phonemes": n.phonemes, "velocity": n.velocity, "stress": n.syl.stress} for n in song.notes],
        "controls": song.controls, "generator": "unmodified supplied MIT VocaloidTTS frontend",
        "transport": "VSQX controller ID aliases + native parser; no GUI", "generative_ai": False}


def write_native_score(song, bank, path: Path, *, articulation="reference", report=None, pitch_shift=0):
    if articulation not in ("connected", "reference"):
        raise ValueError("Unknown articulation mode")
    if articulation == "connected":
        from reference_articulation import connected_song
        song, adaptation = connected_song(song, pitch_shift)
        if report is not None:
            report.update(adaptation)
    elif pitch_shift:
        song = deepcopy(song)
        for note in song.notes:
            note.midi += pitch_shift
    voice = Voicebank(id=bank["compID"], name=bank["name"], display=bank["name"], bs=4, pc=0)
    write_vsqx(song, str(path), voice)
    # Source uses descriptive names; native VSQX4 expects its schema's short IDs.
    # The native sequence uses 480 PPQN even for a higher-resolution VSQX.
    # Convert tick units, not physical timing or controller values.
    tree = ET.parse(path)
    if articulation == "connected":
        # Let the explicit Mandarin PIT and continuous dynamics shape speech;
        # native per-note singing attacks/decays would act on top of them.
        for value in tree.findall(".//{*}nStyle/{*}v"):
            if value.get("id") in ("accent", "decay", "bendDep", "bendLen", "risePort", "fallPort"):
                value.text = "0"
    for value in tree.findall(".//{*}cc/{*}v"):
        if value.get("id") in CC_IDS:
            value.set("id", CC_IDS[value.get("id")])
    if song.resolution != 480:
        for element in tree.iter():
            tag = element.tag.rsplit("}", 1)[-1]
            if tag in ("t", "dur", "playTime") and element.text is not None:
                element.text = str(round(int(element.text) * 480 / song.resolution))
            elif tag == "resolution":
                element.text = "480"
    tree.write(path, encoding="utf-8", xml_declaration=True)
    return path
