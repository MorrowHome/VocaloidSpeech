"""Controlled real-audio audit of our changes to a supplied demo project."""

import argparse
import ctypes as C
import json
from pathlib import Path
import shutil
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from native_engine import NativeEngine, PTR, INT, SIZE
from narration_engine import copy_with_gain
from audio_evidence import inspect_pcm16
from reference_synthesis import CC_IDS
from win_evidence import WindowMonitor


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    output = args.out.resolve()
    output.mkdir(parents=True, exist_ok=False)
    source = ROOT / "ThirdParty/VocaloidTTS_src/demo/vocaloidtts_demo.vsqx"
    engine = None
    evidence, results = [], []
    monitor = WindowMonitor()
    monitor.start()
    try:
        engine = NativeEngine(Path(r"D:\POCALOID5ESV\Editor"), Path(r"C:\Program Files\Common Files\VOCALOID6\Explib"),
            lambda event, **fields: evidence.append({"event": event, **fields}))
        engine.initialize()
        cases = [("01_原始演示工程直渲", False, "none"), ("02_仅转换控制器名称", True, "none"),
            ("03_当前参考版处理", True, "current")]
        for label, aliases, policy in cases:
            path = output / (label + ".vsqx")
            shutil.copyfile(source, path)
            if aliases:
                tree = ET.parse(path)
                for v in tree.findall(".//{*}cc/{*}v"):
                    if v.get("id") in CC_IDS:
                        v.set("id", CC_IDS[v.get("id")])
                tree.write(path, encoding="utf-8", xml_declaration=True)
            raw = output / (label + ".raw.wav")
            try:
                engine.render_vsqx("BK8H76TAEHXWSKDB", path, raw, expression_policy=policy)
                part = engine.part_at(engine.track_at(engine.sequence, 0), 0)
                control_at = engine._bind(engine.vsm, "VIS_VSM_WIVSMMidiPart_controller", PTR, PTR, INT, SIZE)
                value_at = engine._bind(engine.vsm, "VIS_VSM_WIVSMMidiController_value", INT, PTR)
                default_at = engine._bind(engine.vsm, "VIS_VSM_WIVSMMidiPart_defaultControllerValue", INT, PTR, INT)
                min_at = engine._bind(engine.vsm, "VIS_VSM_WIVSMMidiPart_minControllerValue", INT, PTR, INT)
                max_at = engine._bind(engine.vsm, "VIS_VSM_WIVSMMidiPart_maxControllerValue", INT, PTR, INT)
                controls = {i: {"count": engine.count_controllers(part, i), "default": default_at(part, i),
                    "min": min_at(part, i), "max": max_at(part, i),
                    "first": value_at(control_at(part, i, 0)) if engine.count_controllers(part, i) else None} for i in range(14)}
                preview = output / (label + ".wav")
                gain = copy_with_gain(raw, preview, True)
                stats = inspect_pcm16(preview)
                results.append({"case": label, "policy": policy, "control_aliases": aliases,
                    "file": str(preview), "raw": str(raw), "gain_db": gain, "stats": stats, "native_controls": controls})
                print(json.dumps({"case": label, "seconds": stats["duration_seconds"], "character": controls[13], "dynamics": controls[1]}, ensure_ascii=False), flush=True)
            finally:
                engine.release_sequence()
    finally:
        if engine:
            engine.close()
        evidence.append({"event": "runtime.windows", **monitor.stop()})
        (output / "evidence.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
        (output / "comparison.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
