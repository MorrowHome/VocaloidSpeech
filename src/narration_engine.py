"""One native engine and one dictionary frontend reused across an entire batch."""

from array import array
from contextlib import nullcontext
import json
import io
import math
from pathlib import Path
import shutil
import tempfile
import time
import wave

from audio_evidence import inspect_pcm16
from mandarin_frontend import MandarinFrontend
from mandarin_prosody import build_speech_plan, SpeechOptions
from native_engine import FixedScore, NativeEngine
from win_evidence import WindowMonitor, loaded_engine_modules


def wave_with_gain(audio: bytes, match_volume=True, target_rms_dbfs=-24):
    if not match_volume:
        return audio, 0.0
    with wave.open(io.BytesIO(audio), "rb") as wav:
        params = wav.getparams()
        samples = array("h", wav.readframes(wav.getnframes()))
    peak = max(abs(v) for v in samples)
    rms = math.sqrt(sum(v * v for v in samples) / len(samples))
    if not peak or not rms:
        raise ValueError("原生合成结果为空，已停止导出")
    gain = min(32768 * 10 ** (target_rms_dbfs / 20) / rms, 32767 * 10 ** (-1 / 20) / peak)
    scaled = array("h", (round(v * gain) for v in samples))
    target = io.BytesIO()
    with wave.open(target, "wb") as wav:
        wav.setparams(params)
        wav.writeframes(scaled.tobytes())
    return target.getvalue(), 20 * math.log10(gain)


def copy_with_gain(source: Path, target: Path, match_volume: bool, target_rms_dbfs=-24):
    if not match_volume:
        shutil.copyfile(source, target)
        return 0.0
    audio, gain = wave_with_gain(source.read_bytes(), target_rms_dbfs=target_rms_dbfs)
    target.write_bytes(audio)
    return gain


def reference_volume_target(plan):
    # Preserve the source-compatible mode; connected speech must not have its
    # energy knob cancelled by matching every style to the same loudness.
    return -24 + (20 * math.log10(plan["voice_options"]["energy"] / 1.25)
        if plan["composition"]["articulation"] == "connected" else 0)


class NarrationEngine:
    def __init__(self, engine_dir: Path, expression_dir: Path, lexicon_path: Path | None, log):
        self.engine_dir, self.expression_dir = engine_dir, expression_dir
        self.lexicon_path, self.log = lexicon_path, log
        self.engine = self.monitor = None
        self.rendered_sentences = 0

    def __enter__(self):
        self.frontend = MandarinFrontend(self.lexicon_path)
        self.frontend.tokenizer.initialize()
        self.monitor = WindowMonitor()
        self.monitor.start()
        try:
            self.engine = NativeEngine(self.engine_dir, self.expression_dir, self.log)
            self.banks = self.engine.initialize()
            return self
        except Exception:
            self.close()
            raise

    def __exit__(self, *args):
        self.close()

    def close(self):
        try:
            if self.engine:
                self.engine.close()
                self.engine = None
        finally:
            if self.monitor:
                result = self.monitor.stop()
                self.monitor = None
                self.log("runtime.windows", **result)
                if result["visible_worker_windows"]:
                    raise RuntimeError("合成进程出现可见窗口，未通过无界面检查")

    def render(self, text: str, voice_id: str, options: SpeechOptions, output: Path,
            match_volume=True, keep_debug=False, prosody="reference", reference_options=None):
        if prosody == "reference":
            return self._render_reference(text, voice_id, options, output, match_volume, keep_debug, reference_options)
        if prosody != "rules":
            raise ValueError(f"Unknown prosody: {prosody}")
        started = time.perf_counter()
        if output.exists():
            raise FileExistsError(output)
        bank = next((b for b in self.banks if b["compID"] == voice_id and b["language_id"] == 4), None)
        if not bank:
            raise ValueError("指定中文声库未登记；不会替换为其他声库")
        plan = build_speech_plan(text, options, frontend=self.frontend)
        output.parent.mkdir(parents=True, exist_ok=True)
        work_root = output.parent.parent / "debug" if keep_debug else output.parent.parent / ".work"
        work_root.mkdir(exist_ok=True)
        workspace = (nullcontext(tempfile.mkdtemp(prefix="sentence-", dir=work_root)) if keep_debug else
            tempfile.TemporaryDirectory(prefix="sentence-", dir=work_root))
        with workspace as directory:
            work = Path(directory).resolve()
            if work.parent != work_root.resolve():
                raise RuntimeError("临时目录不在本次任务目录内")
            if keep_debug:
                (work / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
            raw = work / "native.wav"
            chunks = []
            with wave.open(str(raw), "wb") as joined:
                joined.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
                for index, chunk in enumerate(plan["chunks"]):
                    path = work / f"{index:03d}.wav"
                    try:
                        result = self.engine.render_fixed(voice_id, path, FixedScore.from_dict(chunk["score"]))
                        stats = inspect_pcm16(path)
                        with wave.open(str(path), "rb") as wav:
                            joined.writeframes(wav.readframes(wav.getnframes()))
                        chunks.append({"frames": stats["frames"], "native_seconds": result["render_seconds"]})
                    finally:
                        self.engine.release_sequence()
            partial = output.with_suffix(".partial.wav")
            gain_db = copy_with_gain(raw, partial, match_volume)
            stats = inspect_pcm16(partial)
            if stats["frames"] != sum(chunk["frames"] for chunk in chunks):
                raise RuntimeError("音频拼接帧数不一致")
            partial.rename(output)
        if not keep_debug:
            try:
                work_root.rmdir()  # Empty, task-owned directory only.
            except OSError:
                pass
        self.rendered_sentences += 1
        return {"text": text, "normalized_text": plan["normalized_text"], "warnings": plan["warnings"],
            "voice_id": voice_id, "file": str(output), "frames": stats["frames"],
            "duration_seconds": stats["duration_seconds"], "gain_db": gain_db,
            "peak_dbfs": stats["peak_dbfs"], "clipped_samples": stats["clipped_samples"],
            "sha256": stats["wav_sha256"], "elapsed_seconds": time.perf_counter() - started,
            "native_seconds": sum(chunk["native_seconds"] for chunk in chunks),
            "syllables": plan["syllable_count"], "chunks": len(chunks)}

    def _render_reference(self, text, voice_id, options, output, match_volume, keep_debug, overrides):
        from reference_synthesis import compose_reference, write_native_score
        started = time.perf_counter()
        if output.exists():
            raise FileExistsError(output)
        bank = next((b for b in self.banks if b["compID"] == voice_id and b["language_id"] == 4), None)
        if not bank:
            raise ValueError("指定中文声库不可用，不会替换其他角色。")
        values = dict(overrides or {})
        style = values.pop("style", "read")
        if overrides is None:
            values.setdefault("rate", options.rate)
        song, plan = compose_reference(text, style, values, self.lexicon_path)
        output.parent.mkdir(parents=True, exist_ok=True)
        work_root = output.parent.parent / ("debug" if keep_debug else ".work")
        work_root.mkdir(exist_ok=True)
        workspace = (nullcontext(tempfile.mkdtemp(prefix="reference-", dir=work_root)) if keep_debug else
            tempfile.TemporaryDirectory(prefix="reference-", dir=work_root))
        with workspace as directory:
            work = Path(directory).resolve()
            if work.parent != work_root.resolve():
                raise RuntimeError("Unsafe reference workspace")
            articulation = plan["composition"]["articulation"]
            plan["native_articulation"] = {"mode": articulation}
            score = write_native_score(song, bank, work / "reference.vsqx", articulation=articulation,
                report=plan["native_articulation"], pitch_shift=plan["composition"]["pitch_shift"])
            if keep_debug:
                (work / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
            raw = work / "native.wav"
            try:
                native = self.engine.render_vsqx(voice_id, score, raw,
                    expression_policy="source" if articulation == "connected" else "current")
                raw_stats = inspect_pcm16(raw)
            finally:
                self.engine.release_sequence()
            partial = output.with_suffix(".partial.wav")
            gain_db = copy_with_gain(raw, partial, match_volume, reference_volume_target(plan))
            stats = inspect_pcm16(partial)
            if stats["frames"] != raw_stats["frames"]:
                raise RuntimeError("Reference export changed PCM frame count")
            partial.rename(output)
        if not keep_debug:
            try:
                work_root.rmdir()
            except OSError:
                pass
        self.rendered_sentences += 1
        return {"text": text, "normalized_text": plan["normalized_text"], "warnings": plan["warnings"],
            "prosody": "reference", "reference_options": plan["voice_options"], "composition": plan["composition"],
            "native_articulation": plan["native_articulation"],
            "volume_target_dbfs": reference_volume_target(plan) if match_volume else None,
            "voice_id": voice_id, "file": str(output), "frames": stats["frames"], "duration_seconds": stats["duration_seconds"],
            "gain_db": gain_db, "peak_dbfs": stats["peak_dbfs"], "clipped_samples": stats["clipped_samples"],
            "sha256": stats["wav_sha256"], "elapsed_seconds": time.perf_counter() - started,
            "native_seconds": native["render_seconds"], "syllables": plan["syllable_count"], "chunks": 1}

    def preview(self, text, voice_id, work_root: Path, reference_options=None):
        """Synthesize current reference settings without creating/exporting WAVs."""
        from reference_synthesis import compose_reference, write_native_score
        started = time.perf_counter()
        bank = next((b for b in self.banks if b["compID"] == voice_id and b["language_id"] == 4), None)
        if bank is None:
            raise ValueError("指定中文声库不可用，不会替换其他角色。")
        values = dict(reference_options or {})
        song, plan = compose_reference(text, values.pop("style", "read"), values, self.lexicon_path)
        work_root = work_root.resolve()
        work_root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="preview-", dir=work_root) as directory:
            work = Path(directory).resolve()
            if work.parent != work_root:
                raise RuntimeError("Unsafe preview workspace")
            mode = plan["composition"]["articulation"]
            adaptation = {"mode": mode}
            score = write_native_score(song, bank, work / "preview.vsqx", articulation=mode, report=adaptation,
                pitch_shift=plan["composition"]["pitch_shift"])
            try:
                native = self.engine.render_vsqx(voice_id, score, None,
                    expression_policy="source" if mode == "connected" else "current")
                inspect_pcm16(native["wave_bytes"])
                audio, gain = wave_with_gain(native["wave_bytes"], target_rms_dbfs=reference_volume_target(plan))
            finally:
                self.engine.release_sequence()
        stats = inspect_pcm16(audio)
        return audio, {"text": text, "voice_id": voice_id, "duration_seconds": stats["duration_seconds"],
            "frames": stats["frames"], "sample_rate": stats["sample_rate"], "gain_db": gain,
            "clipped_samples": stats["clipped_samples"], "pcm_sha256": stats["pcm_sha256"],
            "native_articulation": adaptation, "elapsed_seconds": time.perf_counter() - started,
            "reference_options": plan["voice_options"], "composition": plan["composition"],
            "volume_target_dbfs": reference_volume_target(plan),
            "exported": False, "transport": "memory pipe; native temporary cache may be used"}

    def module_evidence(self):
        return loaded_engine_modules(self.engine_dir)


def merge_sentences(segments, target: Path, gap_ms: int):
    partial = target.with_suffix(".partial.wav")
    silence_frames = round(44100 * gap_ms / 1000)
    cursor = 0
    with wave.open(str(partial), "wb") as merged:
        merged.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
        for i, segment in enumerate(segments):
            if i:
                merged.writeframes(b"\0\0" * silence_frames)
                cursor += silence_frames
            segment["start_frame"] = cursor
            with wave.open(segment["file"], "rb") as source:
                if (source.getnchannels(), source.getsampwidth(), source.getframerate()) != (1, 2, 44100):
                    raise ValueError("片段音频格式不一致")
                frames = source.getnframes()
                while payload := source.readframes(65536):
                    merged.writeframes(payload)
            cursor += frames
            segment["end_frame"] = cursor
    with wave.open(str(partial), "rb") as check:
        if check.getnframes() != cursor:
            raise RuntimeError("合并文件帧数不一致")
    partial.rename(target)
    return {"file": str(target), "frames": cursor, "duration_seconds": cursor / 44100, "gap_ms": gap_ms}
