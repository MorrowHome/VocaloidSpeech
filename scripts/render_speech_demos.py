"""Render the text-only demo manifest; every sample uses the real native backend."""

import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", type=Path, required=True, help="New directory, or choose only absent samples")
    parser.add_argument("--sample", action="append", help="Sample ID; omit to render all manifest entries")
    args = parser.parse_args()
    samples = json.loads((ROOT / "fixtures/speech_demos.json").read_text(encoding="utf-8"))
    if args.sample:
        available = {s["id"] for s in samples}
        if set(args.sample) - available:
            parser.error("Unknown sample ID")
        samples = [s for s in samples if s["id"] in args.sample]
    for sample in samples:
        print(sample["title"], flush=True)
        command = [sys.executable, "-X", "utf8", str(ROOT / "scripts/run_speech.py"),
            "--text", sample["text"], "--voice", sample["voice"],
            "--output", str(args.output_dir / (sample["id"] + ".wav"))]
        result = subprocess.run(command, creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
            capture_output=True, text=True, encoding="utf-8", errors="replace")
        sys.stdout.write(result.stdout)
        sys.stderr.write(result.stderr)
        if result.returncode:
            return result.returncode
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
