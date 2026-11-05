"""Prove source VSQX can pass through native import and produce actual PCM."""
import ctypes as C
import json
from pathlib import Path
import sys
import time
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from native_engine import NativeEngine, SequenceData, PTR, SIZE, INT, WSTR
from reference_rules.prosody import compose, VoiceOptions
from reference_rules.vsqx import write_vsqx
from reference_rules.voicebank import Voicebank
from audio_evidence import inspect_pcm16
from win_evidence import WindowMonitor

output = ROOT / "outputs/reference-native-import-proof2"
output.mkdir(exist_ok=False)
records = []
def log(event, **fields):
    records.append({"event": event, **fields})
engine = NativeEngine(Path(r"D:\POCALOID5ESV\Editor"), Path(r"C:\Program Files\Common Files\VOCALOID6\Explib"), log)
monitor = WindowMonitor()
monitor.start()
try:
    banks = engine.initialize()
    bank = next(b for b in banks if b["compID"] == "BK8H76TAEHXWSKDB")
    song = compose("你好，我是洛天依。", VoiceOptions())
    source = output / "reference.vsqx"
    write_vsqx(song, str(source), Voicebank(bank["compID"], bank["name"], "洛天依 V4 萌"))
    xml = ET.parse(source)
    for value in xml.findall(".//{*}cc/{*}v"):
        value.set("id", {"DYN": "D", "BRE": "B", "BRI": "R", "CLE": "C", "OPE": "O", "GEN": "G", "POR": "T"}.get(value.get("id"), value.get("id")))
    xml.write(source, encoding="utf-8", xml_declaration=True)
    bind = engine._bind
    open_sequence = bind(engine.vsm, "VIS_VSM_WIVSMSequenceManager_openSequence", PTR, PTR, WSTR, WSTR, C.POINTER(SequenceData))
    parser_error = bind(engine.vsm, "VIS_VSM_WIVSMSequenceManager_lastErrorMessageVsqParser", WSTR, PTR)
    track_at = bind(engine.vsm, "VIS_VSM_WIVSMSequence_track", PTR, PTR, SIZE)
    part_at = bind(engine.vsm, "VIS_VSM_WIVSMMidiTrack_part", PTR, PTR, SIZE)
    num_controller = bind(engine.vsm, "VIS_VSM_WIVSMMidiPart_numController", SIZE, PTR, INT)
    data = SequenceData(44100, 4, 0)
    engine.sequence = open_sequence(engine.manager, str(source), str(engine.engine_dir), C.byref(data))
    log("import.returned", success=bool(engine.sequence), manager_error=engine.manager_error(engine.manager), parser_error=parser_error(engine.manager))
    if not engine.sequence:
        raise RuntimeError("Native import failed")
    track = track_at(engine.sequence, 0)
    part = part_at(track, 0)
    actual_voice = engine.get_voice(part)
    if actual_voice != bank["compID"]:
        raise RuntimeError(f"Imported voice mismatch: {actual_voice}")
    log("import.controllers", counts={i: num_controller(part, i) for i in range(14)})
    engine.start_rendering(engine.sequence)
    committed = engine.commit(engine.sequence, False)
    log("commit.returned", success=committed, error=engine.seq_error(engine.sequence))
    if not committed and engine.seq_error(engine.sequence):
        raise RuntimeError(f"Commit failed: {engine.seq_error(engine.sequence)}")
    start = time.perf_counter()
    while not engine.valid_wave(part) and time.perf_counter() - start < 30:
        engine.invoke_observers(engine.sequence)
        time.sleep(.01)
    if not engine.valid_wave(part):
        raise RuntimeError(f"No synthesized wave: {engine.part_error(part)}")
    target = output / "reference.wav"
    result = engine.render_part(part, str(target))
    stats = inspect_pcm16(target)
    log("audio.completed", result=result, voice_id=actual_voice, **stats)
finally:
    engine.close()
    log("runtime.windows", **monitor.stop())
    (output / "evidence.json").write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
for r in records:
    print(json.dumps(r, ensure_ascii=False))
