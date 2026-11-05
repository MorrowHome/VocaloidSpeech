"""Assemble existing evidence; never starts another native render."""

import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs"


def main():
    installation = json.loads((OUT / "installation.json").read_text(encoding="utf-8-sig"))
    inventory_hashes = {Path(f["path"]).name.lower(): f["sha256"] for f in installation["engine_files"]}
    runs = []
    for logfile in ("v4-meng-hello.jsonl", "phase1-luotianyi-v5-ning-hello.jsonl"):
        records = [json.loads(line) for line in (OUT / logfile).read_text(encoding="utf-8").splitlines()]
        by_event = {r["event"]: r for r in records}
        proof = by_event["wav.nonsilent"]
        wav_path = Path(proof["output"])
        pcm_path = wav_path.with_suffix(".pcm")
        assert hashlib.sha256(wav_path.read_bytes()).hexdigest() == proof["wav_sha256"], "WAV changed after native proof"
        assert hashlib.sha256(pcm_path.read_bytes()).hexdigest() == proof["pcm_sha256"], "PCM changed after native proof"
        assert not by_event["runtime.windows"]["visible_worker_windows"], "Visible worker window observed"
        assert proof["bank"]["compID"] == by_event["synthesis.returned"]["voice_id"], "Voice ID mismatch"
        identity = by_event["runtime.identity"]["engine_files"]
        assert all(inventory_hashes[Path(f["path"]).name.lower()] == f["sha256"] for f in identity), "Engine inventory mismatch"
        runs.append({
            "log": str(OUT / logfile), "bank": proof["bank"], "wav": str(wav_path), "pcm": str(pcm_path),
            "frames": proof["frames"], "sample_rate": proof["sample_rate"], "sample_format": proof["sample_format"],
            "duration_seconds": proof["duration_seconds"], "render_seconds": proof["render_seconds"],
            "clipped_samples": proof["clipped_samples"], "pcm_sha256": proof["pcm_sha256"],
            "window_evidence": by_event["runtime.windows"], "loaded_modules": by_event["runtime.loaded"]["modules"],
            "files_match_recorded_proof": True, "engine_hashes_match_installation_inventory": True,
        })
    report = {
        "date_local": "2026-11-05", "timezone": "Asia/Shanghai",
        "headless_installed_bank_pcm_proven": True,
        "retail_environment_verified": False,
        "retail_environment_limitation": "Installed dse.dll Authenticode HashMismatch; vendor bank reference hashes unavailable",
        "v3_status": "Deferred at user's request; data present but absent from native enumeration",
        "phase": 1, "fixture": str(ROOT / "fixtures/hello_luotianyi.json"),
        "streaming_and_first_packet_latency_validated": False,
        "reference_utautts_commit": "677b0b3bd2facba4361d55ade7a0595be369aca8",
        "different_output_pcm": runs[0]["pcm_sha256"] != runs[1]["pcm_sha256"], "runs": runs,
    }
    output = OUT / "phase1-summary.json"
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
