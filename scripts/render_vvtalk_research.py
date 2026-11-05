"""Research-only TyTalk rules -> installed V4 Meng native PCM.

VvTalk code stays in .research and is NOT included in the green application.
This script never imports its GUI/imitation/TTS modules or calls to_vsqx().
"""

from contextlib import redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / ".research/vvtalk-review"),
    str(ROOT / ".research/vvtalk-deps"), str(ROOT / ".venv/Lib/site-packages")]
from narration_engine import NarrationEngine, copy_with_gain
from mandarin_prosody import SpeechOptions
from audio_evidence import inspect_pcm16


def main():
    output = ROOT / "outputs/vvtalk-expert-research"
    output.mkdir(parents=True, exist_ok=False)
    clips, debug = output / "clips", output / "debug"
    clips.mkdir(); debug.mkdir()
    from reliance.tyTalk.talker import Talker
    from reliance.output.vsqxWrite import Writer
    import reliance.global_vars as globals_
    talker = Talker(online=False)
    assert talker.online is False and talker.default_parser == "jieba"
    voice = "BK8H76TAEHXWSKDB"
    texts = [("01_陈述", "妈妈说，今天的天气真好。"),
        ("02_对白", "别着急，我会一直陪着你。你可以慢慢告诉我。"),
        ("03_疑问", "你刚才说什么？我们不是已经约好了吗？")]
    results = []
    with (output / "native.jsonl").open("x", encoding="utf-8") as stream:
        def log(event, **fields):
            stream.write(json.dumps({"event": event, **fields}, ensure_ascii=False) + "\n")
            stream.flush()
        with NarrationEngine(Path(r"D:\POCALOID5ESV\Editor"),
                Path(r"C:\Program Files\Common Files\VOCALOID6\Explib"), None, log) as narrator:
            for label, text in texts:
                current = narrator.render(text, voice, SpeechOptions(), clips / (label + "_现方案.wav"),
                    reference_options={"style": "read"}, keep_debug=True)
                results.append({"planner": "current read preset", **current})
                captured = io.StringIO()
                with redirect_stdout(captured):
                    # Follow VvTalk core.py's actual defaults, not Talker's older
                    # standalone exporter (whose PBS/default style differ).
                    result = talker.get_result(text, speed=1., vsqx=True, pbs=17)
                    writer = Writer([[list(result["chr"]), list(result["py"]), result["timing"],
                        result["pit"], (), ()]], adjust_consonants=False, height=61, pbs=17)
                    project = debug / (label + ".vsqx")
                    writer.write_at(str(project))
                (debug / (label + ".frontend.log")).write_text(captured.getvalue(), encoding="utf-8")
                (debug / (label + ".api.json")).write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
                tree = ET.parse(project)
                part = tree.find(".//{*}vsPart")
                assert tree.find(".//{*}vVoice/{*}id").text == voice
                notes = part.findall("{*}note")
                assert len(notes) == len(result["timing"]) and notes
                lead = round(180 / globals_.ms_per_dot)
                release = round(220 / globals_.ms_per_dot)
                for element in notes + part.findall("{*}cc"):
                    tick = element.find("{*}t")
                    tick.text = str(int(tick.text) + lead)
                namespace = part.tag.split("}")[0] + "}"
                end = max(int(n.find("{*}t").text) + int(n.find("{*}dur").text) for n in notes)
                first_p = next(cc.find("{*}v").text for cc in part.findall("{*}cc") if cc.find("{*}v").get("id") == "P")
                insertion = next(i for i, element in enumerate(part) if element.tag == namespace + "cc")
                for tick, cid, value in reversed(((0, "S", 17), (0, "P", first_p), (0, "D", 64), (end + release, "D", 64))):
                    cc = ET.Element(namespace + "cc")
                    ET.SubElement(cc, namespace + "t").text = str(tick)
                    ET.SubElement(cc, namespace + "v", id=cid).text = str(value)
                    part.insert(insertion, cc)
                part.find("{*}playTime").text = str(max(int(part.find("{*}playTime").text), end + release))
                tree.write(project, encoding="utf-8", xml_declaration=True)
                raw, target = debug / (label + ".native.wav"), clips / (label + "_VvTalk专家规则.wav")
                try:
                    native = narrator.engine.render_vsqx(voice, project, raw, expression_policy="source")
                    gain = copy_with_gain(raw, target, True)
                    stats = inspect_pcm16(target)
                finally:
                    narrator.engine.release_sequence()
                row = {"planner": "VvTalk TyTalk offline expert rules + original Writer", "text": text,
                    "file": str(target), "voice_id": voice, "midi_base": 61, "pbs": 17,
                    "duration_seconds": stats["duration_seconds"], "clipped_samples": stats["clipped_samples"],
                    "note_count": len(notes), "gain_db": gain, "sha256": stats["wav_sha256"],
                    "adapter": "180 ms pre-roll / 220 ms release; carry PBS/PIT from tick 0; native default dynamics",
                    "native_seconds": native["render_seconds"]}
                results.append(row)
                print(json.dumps({"case": label, "current_seconds": current["duration_seconds"],
                    "vvtalk_seconds": row["duration_seconds"], "notes": len(notes)}, ensure_ascii=False), flush=True)
    import numpy, pypinyin
    report = {"upstream": "https://github.com/GalaxieT/VvTalk", "commit": "4c8f7c047a9dd864750f636f4010a8a7b0ee8619",
        "license": "CC BY-NC-SA 4.0; original code in .research only; not bundled in the application",
        "offline": True, "generative_ai": False, "editor_launched": False,
        "pypinyin": pypinyin.__version__, "numpy": numpy.__version__, "pypinyin_dict": "0.9.0",
        "subjective_quality_accepted": False, "samples": results}
    (output / "samples.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
