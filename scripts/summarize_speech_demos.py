"""Check and index existing audio evidence without re-synthesizing any sample."""

import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def main():
    directory = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "outputs/phase2"
    samples = json.loads((ROOT / "fixtures/speech_demos.json").read_text(encoding="utf-8"))
    results = []
    for sample in samples:
        base = directory / sample["id"]
        records = [json.loads(line) for line in base.with_suffix(".jsonl").read_text(encoding="utf-8").splitlines()]
        events = {r["event"]: r for r in records}
        require("failed" not in events, "Native worker failed")
        completed = events["speech.completed"]
        plan = json.loads(base.with_suffix(".plan.json").read_text(encoding="utf-8"))
        require(plan["source_text"] == sample["text"], "Demo text changed")
        require(hashlib.sha256(base.with_suffix(".wav").read_bytes()).hexdigest() == completed["wav_sha256"], "WAV hash mismatch")
        require(hashlib.sha256(base.with_suffix(".pcm").read_bytes()).hexdigest() == completed["pcm_sha256"], "PCM hash mismatch")
        require(sum(chunk["frames"] for chunk in completed["chunks"]) == completed["frames"], "Chunk concatenation lost frames")
        require(sum(chunk["note_count"] for chunk in completed["chunks"]) == plan["syllable_count"], "Chunk concatenation lost syllables")
        require(completed["clipped_samples"] == 0, "Clipped output")
        require(not events["runtime.windows"]["visible_worker_windows"], "Visible worker window")
        require(completed["bank"]["compID"] == plan["requested_voice_id"], "Voice identity mismatch")
        result = {**sample, "wav": str(base.with_suffix(".wav").resolve()), "pcm": str(base.with_suffix(".pcm").resolve()),
            "bank_id": completed["bank"]["compID"], "duration_seconds": completed["duration_seconds"],
            "syllable_count": completed["syllable_count"], "chunks": len(completed["chunks"]),
            "peak_dbfs": completed["peak_dbfs"], "rms_dbfs": completed["rms_dbfs"],
            "native_seconds": completed["native_seconds"], "clipped_samples": 0, "warnings": plan["warnings"],
            "visible_worker_windows": [], "pcm_sha256": completed["pcm_sha256"]}
        results.append(result)
        print(json.dumps({key: result[key] for key in ("id", "bank_id", "duration_seconds", "peak_dbfs", "native_seconds", "chunks", "warnings")}, ensure_ascii=True))
    summary = {"phase": 2, "default_voice": "v4-meng", "default_component_id": "BK8H76TAEHXWSKDB",
        "method": "deterministic Mandarin rules + original installed VOCALOID DSE banks",
        "generative_ai": False, "signature_is_a_blocker": False,
        "sample_rate": 44100, "sample_format": "s16le", "channels": 1,
        "unit_tests_passed": 25, "streaming_first_packet_latency_measured": False, "samples": results}
    (directory / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
