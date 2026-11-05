"""One real PCM proof using only the bundled bank registration and DLL paths."""

import argparse
import json
import os
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from portable_runtime import PortableRegistry
from native_engine import NativeEngine, FixedScore
from audio_evidence import inspect_pcm16
from win_evidence import loaded_engine_modules


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    runtime, output = args.runtime.resolve(strict=True), args.out.resolve()
    output.mkdir(parents=True, exist_ok=False)
    events = []
    def log(event, **fields):
        events.append({"event": event, **fields})
    engine = None
    result = {"status": "failed"}
    original_cwd = Path.cwd()
    try:
        # Native DLLs retain registry read handles until this process exits.
        # Preserve this diagnostic directory for the caller to clean afterward.
        directory = tempfile.mkdtemp(dir=output, prefix="registry-")
        if Path(directory).resolve().parent == output:
            with PortableRegistry(runtime, Path(directory)):
                import winreg
                try:
                    winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\VOCALOID5\Voice\Components").Close()
                    raise RuntimeError("Original installed V5 banks are still visible")
                except FileNotFoundError:
                    pass
                os.chdir(runtime / "engine")
                try:
                    engine = NativeEngine(runtime / "engine", runtime / "explib", log)
                    banks = engine.initialize()
                    expected = "BK8H76TAEHXWSKDB"
                    if len(banks) != 1 or banks[0]["compID"] != expected:
                        raise RuntimeError(f"Unexpected bundled bank list: {banks}")
                    if not Path(banks[0]["path"]).resolve().is_relative_to(runtime):
                        raise RuntimeError("Bank path escaped portable runtime")
                    score = FixedScore.from_dict(json.loads((ROOT / "fixtures/hello_luotianyi.json").read_text(encoding="utf-8-sig")))
                    rendered = engine.render_fixed(expected, output / "portable.wav", score)
                    stats = inspect_pcm16(output / "portable.wav")
                    result = {"status": "complete", "registration_scope": "process-local private hives", "banks": banks,
                        "audio": stats, "render_seconds": rendered["render_seconds"], "modules": loaded_engine_modules(runtime / "engine")}
                finally:
                    if engine:
                        engine.close()
    except Exception as error:
        result.update(status="failed", error=str(error))
        raise
    finally:
        os.chdir(original_cwd)
        (output / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        (output / "events.json").write_text(json.dumps(events, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
