"""Public CLI: keep native crashes and hangs outside the caller process."""

import argparse
from pathlib import Path
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--timeout", type=float, default=120)
    args, speech_args = parser.parse_known_args()
    if not 1 <= args.timeout <= 900:
        parser.error("--timeout must be 1..900 seconds")
    try:
        result = subprocess.run([sys.executable, "-X", "utf8", str(Path(__file__).with_name("speak.py")), *speech_args],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=args.timeout,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0)
        sys.stdout.write(result.stdout)
        sys.stderr.write(result.stderr)
        return result.returncode
    except subprocess.TimeoutExpired:
        print("Native speech worker timed out. Partial files are not successful outputs.", file=sys.stderr)
        return 124


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
