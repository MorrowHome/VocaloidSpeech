"""Package the selected A profile and verify existing native results, without rendering."""

from array import array
import hashlib
import json
import math
from pathlib import Path
import wave

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs/quality-fix"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def main():
    entries = [
        ("01_v4_meng_layout_fix", "01_layout_fix.listen.wav", "日常朗读"),
        ("03_v4_meng_layout_fix_questions", "03_questions.listen.wav", "疑问与连读"),
        ("04_v4_meng_layout_fix_story", "04_story.listen.wav", "数字与叙事"),
    ]
    results = []
    for stem, preview_name, title in entries:
        base = OUT / stem
        records = [json.loads(line) for line in base.with_suffix(".jsonl").read_text(encoding="utf-8").splitlines()]
        events = {r["event"]: r for r in records}
        done = events["speech.completed"]
        require("failed" not in events, "Worker failed")
        require(done["bank"]["compID"] == "BK8H76TAEHXWSKDB", "Wrong default voice")
        require(done["clipped_samples"] == 0, "Clipped native audio")
        require(not events["runtime.windows"]["visible_worker_windows"], "Visible worker window")
        require(sum(c["frames"] for c in done["chunks"]) == done["frames"], "Concatenation frame mismatch")
        require(hashlib.sha256(base.with_suffix(".wav").read_bytes()).hexdigest() == done["wav_sha256"], "Native WAV changed")
        require(hashlib.sha256(base.with_suffix(".pcm").read_bytes()).hexdigest() == done["pcm_sha256"], "Native PCM changed")
        expressions = [r for r in records if r["event"] == "note.expression.readback"]
        require(bool(expressions) and all(e["opening"] == 127 and not e["rise_port"] and not e["fall_port"] for e in expressions), "Incorrect native expression")
        preview = OUT / preview_name
        if not preview.exists():
            with wave.open(str(base.with_suffix(".wav")), "rb") as wav:
                params = wav.getparams()
                samples = array("h", wav.readframes(wav.getnframes()))
            rms = math.sqrt(sum(v * v for v in samples) / len(samples))
            gain = min(32768 * 10 ** (-24 / 20) / rms, 32767 * 10 ** (-1 / 20) / max(abs(v) for v in samples))
            scaled = array("h", (round(v * gain) for v in samples))
            with wave.open(str(preview), "wb") as wav:
                wav.setparams(params)
                wav.writeframes(scaled.tobytes())
        with wave.open(str(preview), "rb") as wav:
            require(wav.getnframes() == done["frames"], "Preview frame mismatch")
            samples = array("h", wav.readframes(wav.getnframes()))
        require(max(abs(v) for v in samples) < 32767, "Preview clipped")
        results.append({"title": title, "native_wav": str(base.with_suffix(".wav")),
            "pcm": str(base.with_suffix(".pcm")), "preview": str(preview),
            "duration_seconds": done["duration_seconds"], "syllable_count": done["syllable_count"],
            "chunks": len(done["chunks"]), "native_expression_verified": True,
            "preview_sha256": hashlib.sha256(preview.read_bytes()).hexdigest()})
    old = json.loads((ROOT / "outputs/phase2/02_v4_meng_daily.plan.json").read_text(encoding="utf-8"))
    new = json.loads((OUT / "01_v4_meng_layout_fix.plan.json").read_text(encoding="utf-8"))
    require(old["chunks"][0]["score"] == new["chunks"][0]["score"], "Fix-only comparison changed its score")
    report = {"date_local": "2026-11-05", "selected_profile": "A: rules + corrected native expression layout",
        "selection_basis": "User selected A over reference-frontend B in the matched-volume comparison",
        "default_voice": "v4-meng", "default_prosody": "rules", "unit_tests_passed": 32,
        "fix_only_comparison_score_unchanged": True, "naturalness_accepted": False,
        "note": "Relative A/B preference is not acceptance of overall naturalness",
        "preview_processing": "one fixed gain, approximately -24 dBFS overall RMS, -1 dBFS peak ceiling",
        "samples": results}
    (OUT / "accepted-profile.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"selected_profile": report["selected_profile"], "samples": results}, ensure_ascii=True))


if __name__ == "__main__":
    main()
