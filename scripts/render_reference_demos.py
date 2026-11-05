"""Real V4 Meng demos using the complete source frontend and native renderer."""

import argparse
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from narration_engine import NarrationEngine
from mandarin_prosody import SpeechOptions
from portable_runtime import PortableRegistry


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--runtime", type=Path, default=ROOT / "outputs/portable-resource-stage")
    args = parser.parse_args()
    output, runtime = args.out.resolve(), args.runtime.resolve(strict=True)
    output.mkdir(parents=True, exist_ok=False)
    registry = output / "registry"
    registry.mkdir()
    clips = output / "clips"
    clips.mkdir()
    cases = [
        ("01_原A对照", "你好，我想买一把雨伞，不是一本书。", "rules", "read"),
        ("02_源码自然朗读", "你好，我想买一把雨伞，不是一本书。", "reference", "read"),
        ("03_甜系角色台词", "今天终于见到你了，真开心！我们一起出去走走，好不好？", "reference", "sweet"),
        ("04_温柔角色台词", "别着急，我会一直陪着你。今天发生了什么？你可以慢慢告诉我。", "reference", "soft"),
        ("05_戏剧角色台词", "等等，你刚才说什么？这怎么可能！我一定会找到答案。", "reference", "drama"),
    ]
    results = []
    with (output / "native.jsonl").open("x", encoding="utf-8") as stream:
        def log(event, **values):
            stream.write(json.dumps({"event": event, **values}, ensure_ascii=False) + "\n")
            stream.flush()
        with PortableRegistry(runtime, registry):
            os.chdir(runtime / "engine")
            with NarrationEngine(runtime / "engine", runtime / "explib", None, log) as narrator:
                for name, text, prosody, style in cases:
                    result = narrator.render(text, "BK8H76TAEHXWSKDB", SpeechOptions(), clips / (name + ".wav"),
                        keep_debug=True, prosody=prosody, reference_options={"style": style} if prosody == "reference" else None)
                    results.append({"title": name, **result})
                    print(f"{name}: {result['duration_seconds']:.2f}s -> {result['file']}", flush=True)
    (output / "samples.json").write_text(json.dumps({"voice": "V4 Meng", "volume": "constant gain only, -24 dBFS RMS / -1 dBFS peak ceiling",
        "subjective_naturalness_accepted": False, "samples": results}, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
