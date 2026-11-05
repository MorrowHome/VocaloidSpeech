"""Offline rule-driven Mandarin reader, executed in a disposable native worker."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time
import traceback
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from audio_evidence import inspect_pcm16
from mandarin_prosody import build_speech_plan, SpeechOptions
from native_engine import FixedScore, NativeEngine
from win_evidence import engine_identity, loaded_engine_modules, WindowMonitor
from voice_config import DEFAULT_VOICE, VOICES

def main():
    parser = argparse.ArgumentParser(description="Rule-driven Mandarin -> installed VOCALOID V4/V5 WAV and PCM")
    text_group = parser.add_mutually_exclusive_group(required=True)
    text_group.add_argument("--text")
    text_group.add_argument("--text-file", type=Path, help="UTF-8 input file")
    parser.add_argument("--voice", choices=VOICES, default=DEFAULT_VOICE)
    parser.add_argument("--voice-id", help="Explicit registered CHS component ID; overrides --voice")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--rate", type=float, default=1.0)
    parser.add_argument("--prosody", choices=("reference", "rules"), default="rules",
        help="reference: supplied VocaloidTTS rules; rules: experimental linguistic frontend")
    parser.add_argument("--pitch", type=float, help="MIDI anchor; default 67 for reference, 63 for rules")
    parser.add_argument("--tone-strength", type=float, default=1.0)
    parser.add_argument("--pause-scale", type=float, default=1.0)
    parser.add_argument("--lexicon", type=Path)
    parser.add_argument("--plan-only", action="store_true")
    parser.add_argument("--engine-dir", type=Path, default=Path(r"D:\POCALOID5ESV\Editor"))
    parser.add_argument("--expression-dir", type=Path, default=Path(r"C:\Program Files\Common Files\VOCALOID6\Explib"))
    args = parser.parse_args()
    output = args.output.resolve()
    if output.suffix.lower() != ".wav":
        parser.error("--output must end in .wav")
    output.parent.mkdir(parents=True, exist_ok=True)
    plan_path, log_path, pcm_path = (output.with_suffix(suffix) for suffix in (".plan.json", ".jsonl", ".pcm"))
    partial = output.with_name(output.stem + ".partial.wav")
    partial_pcm = partial.with_suffix(".pcm")
    parts_dir = output.with_name(output.stem + ".parts")
    for path in (output, plan_path, log_path, pcm_path, partial, partial_pcm, parts_dir):
        if path.exists():
            raise FileExistsError(f"Refusing to overwrite existing result/evidence: {path}")
    started = time.perf_counter()
    engine = monitor = None
    with log_path.open("x", encoding="utf-8") as evidence:
        def log(event, **fields):
            record = {"time_utc": datetime.now(timezone.utc).isoformat(), "event": event, **fields}
            evidence.write(json.dumps(record, ensure_ascii=False) + "\n")
            evidence.flush()
            compact = {key: fields[key] for key in ("chunk", "note_count", "count", "seconds", "output", "duration_seconds", "syllable_count", "error") if key in fields}
            print(json.dumps({"event": event, **compact}, ensure_ascii=False), flush=True)
        try:
            text = args.text if args.text is not None else args.text_file.read_text(encoding="utf-8-sig")
            pitch = args.pitch if args.pitch is not None else 67.0 if args.prosody == "reference" else 63.0
            options = SpeechOptions(args.rate, pitch, args.tone_strength, args.pause_scale)
            if args.prosody == "reference":
                from reference_adapter import build_reference_plan
                plan = build_reference_plan(text, options, args.lexicon)
            else:
                plan = build_speech_plan(text, options, args.lexicon)
            plan["prosody_profile"] = args.prosody
            voice_id = args.voice_id or VOICES[args.voice]
            plan["requested_voice_id"] = voice_id
            plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            log("speech.planned", syllable_count=plan["syllable_count"], chunks=len(plan["chunks"]),
                normalized_text=plan["normalized_text"], warnings=plan["warnings"], plan=str(plan_path))
            if args.plan_only:
                log("plan.only", synthesis_proven=False)
                return 0
            monitor = WindowMonitor()
            monitor.start()
            log("runtime.identity", files=engine_identity(args.engine_dir))
            engine = NativeEngine(args.engine_dir, args.expression_dir, log)
            engine.initialize()
            bank = next((b for b in engine.banks if b["compID"] == voice_id), None)
            if bank is None or bank["language_id"] != 4:
                raise ValueError("Requested registered Mandarin voicebank is unavailable; no fallback")
            parts_dir.mkdir()
            chunk_results = []
            native_started = time.perf_counter()
            with wave.open(str(partial), "wb") as joined:
                joined.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
                for index, chunk in enumerate(plan["chunks"]):
                    chunk_path = parts_dir / f"{index:03d}.wav"
                    result = engine.render_fixed(voice_id, chunk_path, FixedScore.from_dict(chunk["score"]))
                    stats = inspect_pcm16(chunk_path)
                    with wave.open(str(chunk_path), "rb") as source:
                        joined.writeframes(source.readframes(source.getnframes()))
                    chunk_results.append({**result, **stats})
                    log("chunk.completed", chunk=index, note_count=result["note_count"], duration_seconds=stats["duration_seconds"])
                    engine.release_sequence()
            native_seconds = time.perf_counter() - native_started
            modules = loaded_engine_modules(args.engine_dir)
            if not any(Path(p).name.lower() == "dse_dft.dll" for p in modules):
                raise RuntimeError("The expected native synthesis core was not loaded")
            log("runtime.loaded", modules=modules)
            engine.close()
            engine = None
            windows = monitor.stop()
            monitor = None
            log("runtime.windows", **windows)
            if windows["visible_worker_windows"]:
                raise RuntimeError("Visible native worker window detected")
            stats = inspect_pcm16(partial, partial_pcm)
            partial.rename(output)
            partial_pcm.rename(pcm_path)
            log("speech.completed", output=str(output), pcm=str(pcm_path), plan=str(plan_path),
                bank=bank, chunks=chunk_results, native_seconds=native_seconds, worker_seconds=time.perf_counter() - started,
                syllable_count=plan["syllable_count"], rule_driven=True, generative_ai=False,
                signature_status_is_blocking=False, **stats)
            return 0
        except Exception as error:
            log("failed", error=str(error), traceback=traceback.format_exc())
            return 1
        finally:
            try:
                if engine:
                    engine.close()
            finally:
                if monitor:
                    log("runtime.windows", **monitor.stop())


if __name__ == "__main__":
    sys.exit(main())
