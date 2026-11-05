"""Phase 1 only: fixed original-bank notes -> actual native WAV, with evidence."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import traceback
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from native_engine import FixedScore, NativeEngine
from audio_evidence import inspect_pcm16
from win_evidence import engine_identity, loaded_engine_modules, WindowMonitor


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine-dir", type=Path, default=Path(r"D:\POCALOID5ESV\Editor"))
    parser.add_argument("--expression-dir", type=Path, default=Path(r"C:\Program Files\Common Files\VOCALOID6\Explib"))
    parser.add_argument("--voice-id")
    parser.add_argument("--fixture", type=Path, default=Path(__file__).resolve().parents[1] / "fixtures/two_ah.json")
    parser.add_argument("--output", type=Path, default=Path("outputs/fixed-ah.wav"))
    parser.add_argument("--log", type=Path)
    args = parser.parse_args()
    if args.log is None:
        args.log = args.output.with_suffix(".jsonl") if args.voice_id else Path("outputs") / (
            "inventory-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".jsonl")
    args.log.parent.mkdir(parents=True, exist_ok=True)
    engine = None
    monitor = WindowMonitor()
    started = time.perf_counter()
    with args.log.open("x", encoding="utf-8") as evidence:
        def log(event, **fields):
            value = {"time_utc": datetime.now(timezone.utc).isoformat(), "event": event, **fields}
            line = json.dumps(value, ensure_ascii=False)
            evidence.write(line + "\n")
            evidence.flush()
            print(line, flush=True)
        try:
            monitor.start()
            if args.voice_id and args.output.exists():
                raise FileExistsError(f"Refusing to overwrite existing evidence: {args.output}")
            partial = args.output.with_name(args.output.stem + ".partial.wav")
            pcm = args.output.with_suffix(".pcm")
            partial_pcm = partial.with_suffix(".pcm")
            if args.voice_id and any(p.exists() for p in (partial, pcm, partial_pcm)):
                raise FileExistsError("Refusing to overwrite existing PCM or partial evidence")
            score = FixedScore.from_dict(json.loads(args.fixture.read_text(encoding="utf-8")))
            log("runtime.identity", engine_files=engine_identity(args.engine_dir), python=sys.version)
            engine = NativeEngine(args.engine_dir, args.expression_dir, log)
            banks = engine.initialize()
            if args.voice_id:
                rendered = engine.render_fixed(args.voice_id, partial, score)
                modules = loaded_engine_modules(args.engine_dir)
                log("runtime.loaded", modules=modules)
                if not any(Path(p).name.lower() == "dse_dft.dll" for p in modules):
                    raise RuntimeError("Expected native DSE_DFT synthesis core was not loaded")
                engine.close()
                engine = None
                windows = monitor.stop()
                monitor = None
                log("runtime.windows", **windows)
                if windows["visible_worker_windows"]:
                    raise RuntimeError("A visible worker window was observed; headless proof rejected")
                stats = inspect_pcm16(partial, partial_pcm)
                partial.rename(args.output)
                partial_pcm.rename(pcm)
                rendered["output"] = str(args.output.resolve())
                log("wav.nonsilent", **stats, **rendered,
                    worker_seconds=time.perf_counter() - started,
                    fixture=str(args.fixture.resolve()),
                    retail_environment_verified=False,
                    claim="installed-bank headless PCM proof; vendor authenticity not certified")
            else:
                log("enumeration.only", count=len(banks), synthesis_proven=False)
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
