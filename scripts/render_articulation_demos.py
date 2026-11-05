"""Before/after audio for syllable continuity and first/last syllables."""

import argparse
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from portable_runtime import PortableRegistry
from narration_engine import NarrationEngine
from mandarin_prosody import SpeechOptions


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    output = args.out.resolve()
    output.mkdir(parents=True, exist_ok=False)
    clips = output / "clips"
    clips.mkdir()
    runtime = (ROOT / "outputs/portable-resource-stage").resolve(strict=True)
    registry = output / "private-registry"
    registry.mkdir()
    cases = [
        ("01_修正前_逐字包络", "你好，我想买一把雨伞，不是一本书。", "read", "reference"),
        ("02_修正后_连续包络", "你好，我想买一把雨伞，不是一本书。", "read", "connected"),
        ("03_首尾与轻声", "妈妈的朋友说，今天的世界真不错。", "read", "connected"),
        ("04_角色对白", "别着急，我会一直陪着你。今天发生了什么？你可以慢慢告诉我。", "soft", "connected"),
    ]
    samples = []
    with (output / "native.jsonl").open("x", encoding="utf-8") as stream:
        def log(event, **fields):
            stream.write(json.dumps({"event": event, **fields}, ensure_ascii=False) + "\n")
            stream.flush()
        with PortableRegistry(runtime, registry):
            os.chdir(runtime / "engine")
            with NarrationEngine(runtime / "engine", runtime / "explib", None, log) as narrator:
                for name, text, style, articulation in cases:
                    result = narrator.render(text, "BK8H76TAEHXWSKDB", SpeechOptions(), clips / (name + ".wav"),
                        keep_debug=True, prosody="reference", reference_options={"style": style, "articulation": articulation})
                    samples.append({"title": name, **result})
                    print(json.dumps({"title": name, "seconds": result["duration_seconds"],
                        "native_articulation": result["native_articulation"]}, ensure_ascii=False), flush=True)
    (output / "samples.json").write_text(json.dumps({"voice": "BK8H76TAEHXWSKDB / V4 Meng",
        "subjective_naturalness_accepted": False, "samples": samples}, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
