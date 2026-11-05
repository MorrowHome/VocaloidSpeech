"""Run the native probe in a disposable process with a hard timeout."""

import argparse
from pathlib import Path
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--timeout", type=float, default=45)
    args, probe_args = parser.parse_known_args()
    if not 1 <= args.timeout <= 300:
        parser.error("--timeout must be between 1 and 300 seconds")
    try:
        result = subprocess.run(
            [sys.executable, "-X", "utf8", str(Path(__file__).with_name("probe_native.py")), *probe_args],
            timeout=args.timeout,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        sys.stdout.write(result.stdout)
        sys.stderr.write(result.stderr)
        return result.returncode
    except subprocess.TimeoutExpired:
        print("Native worker timed out; no success is claimed. Inspect its .jsonl and .partial.wav.", file=sys.stderr)
        return 124


if __name__ == "__main__":
    sys.exit(main())
