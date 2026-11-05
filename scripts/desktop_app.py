"""Windowed entry point; the same executable also hosts the native worker."""

import argparse
from pathlib import Path
import sys

if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))


def main():
    if Path(sys.executable).stem.lower().endswith("cli") or "--cli" in sys.argv[1:]:
        sys.argv = [argument for argument in sys.argv if argument != "--cli"]
        for stream in (sys.stdout, sys.stderr):
            if stream is not None and hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8")
        from narrate import main as narrate_main
        return narrate_main()
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--worker", type=Path)
    parser.add_argument("--runtime", type=Path)
    parser.add_argument("--data-dir", type=Path)
    args = parser.parse_args()
    if args.worker:
        from desktop_worker import run_request
        return run_request(args.worker)
    from desktop_ui import launch
    launch(args.runtime, args.data_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
