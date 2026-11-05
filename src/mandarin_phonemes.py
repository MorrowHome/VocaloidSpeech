"""Strict Mandarin -> VOCALOID CHS phoneme mapping.

Mapping adapted from VocaloidTTS contributors (2026), MIT License.
See licenses/VocaloidTTS-MIT.txt. Unsupported syllables never become an 'ah'.
"""

INITIALS = {
    "b": "p", "p": "p_h", "m": "m", "f": "f", "d": "t", "t": "t_h", "n": "n", "l": "l",
    "g": "k", "k": "k_h", "h": "x", "j": "ts\\", "q": "ts\\_h", "x": "s\\",
    "zh": "ts`", "ch": "ts`_h", "sh": "s`", "r": "z`", "z": "ts", "c": "ts_h", "s": "s",
}
FINALS = {
    "a": "a", "o": "o", "e": "7", "i": "i", "u": "u", "v": "y",
    "ai": "aI", "ei": "ei", "ao": "AU", "ou": "@U", "an": "a_n", "en": "@_n",
    "ang": "AN", "eng": "@N", "ong": "UN", "ia": "ia", "ie": "iE_r", "iao": "iAU", "iu": "i@U",
    "ian": "iE_n", "in": "i_n", "iang": "iAN", "ing": "iN", "iong": "iUN",
    "ua": "ua", "uo": "uo", "uai": "uaI", "ui": "uei", "uan": "ua_n", "un": "u@_n",
    "uang": "uAN", "ueng": "u@N", "ve": "yE_r", "van": "y{_n", "vn": "y_n", "er": "@`",
}
ZERO = {
    "yi": "i", "ya": "ia", "ye": "iE_r", "yao": "iAU", "you": "i@U", "yan": "iE_n",
    "yin": "i_n", "yang": "iAN", "ying": "iN", "yong": "iUN", "yu": "y", "yue": "yE_r",
    "yuan": "y{_n", "yun": "y_n", "wu": "u", "wa": "ua", "wo": "uo", "wai": "uaI",
    "wei": "uei", "wan": "ua_n", "wen": "u@_n", "wang": "uAN", "weng": "u@N", "yo": "j o",
    "n": "@_n", "ng": "@N", "m": "m", "ê": "E",
}


def phonemes(pinyin: str) -> str:
    py = pinyin.lower().replace("ü", "v").replace("u:", "v")
    if py in ZERO:
        return ZERO[py]
    initial = next((key for key in ("zh", "ch", "sh", *INITIALS) if py.startswith(key) and len(py) > len(key)), "")
    final = py[len(initial):]
    if initial in ("j", "q", "x") and final.startswith("u"):
        final = "v" + final[1:]
    if initial in ("n", "l") and final == "ue":
        final = "ve"
    if initial in ("b", "p", "m", "f") and final == "o":
        final = "uo"
    if final == "i" and initial in ("z", "c", "s"):
        vowel = "i\\"
    elif final == "i" and initial in ("zh", "ch", "sh", "r"):
        vowel = "i`"
    else:
        vowel = FINALS.get(final)
    if vowel is None:
        raise ValueError(f"No VOCALOID CHS phoneme mapping for pinyin {pinyin!r}")
    return " ".join(filter(None, (INITIALS.get(initial), vowel)))
