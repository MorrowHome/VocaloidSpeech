"""Isolated native worker for the desktop app. Progress is file-based for pythonw."""

from datetime import datetime
import json
import os
from pathlib import Path
import sys
import time
import traceback

from desktop_export import publish_audio
from narration_text import split_text


def write_json(path, data):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def run_preview_request(request, job):
    """Send sentence audio to the parent pipe; never touch an export directory."""
    from preview_transport import send_audio, worker_audio_output
    result = {"status": "initializing", "mode": "preview", "files": [], "segments": [],
        "worker_pid": os.getpid(), "voice": "v4-meng", "exported": False}
    started = time.perf_counter()
    with (job / "progress.jsonl").open("w", encoding="utf-8") as events:
        def event(kind, **data):
            events.write(json.dumps({"event": kind, **data}, ensure_ascii=False) + "\n")
            events.flush()
        try:
            sentences = split_text(request["text"])
            if not sentences:
                raise ValueError("请输入要试听的文字。")
            runtime = Path(request["runtime"]).resolve(strict=True)
            registry = job / "registry"
            registry.mkdir()
            audio_work = job / "audio_work"
            audio_work.mkdir()
            result["total"] = len(sentences)
            write_json(job / "result.json", result)
            event("initializing", total=len(sentences))
            from portable_runtime import PortableRegistry
            from narration_engine import NarrationEngine
            from voice_config import VOICES
            reference = dict(request.get("reference", {}))
            reference["rate"] = float(request.get("rate", reference.get("rate", 1)))
            with worker_audio_output() as stream, (job / "native.jsonl").open("w", encoding="utf-8") as native_log:
                def log(kind, **data):
                    native_log.write(json.dumps({"event": kind, **data}, ensure_ascii=False) + "\n")
                    native_log.flush()
                with PortableRegistry(runtime, registry):
                    os.chdir(runtime / "engine")
                    with NarrationEngine(runtime / "engine", runtime / "explib", None, log) as narrator:
                        bank = next((b for b in narrator.banks if b["compID"] == VOICES["v4-meng"]), None)
                        if bank is None or not Path(bank["path"]).resolve().is_relative_to(runtime):
                            raise RuntimeError("绿色包内的 V4 萌声库未能独立加载。")
                        result.update(status="rendering", bank_path=bank["path"])
                        event("ready")
                        for index, sentence in enumerate(sentences):
                            if (job / "cancel").exists():
                                result["status"] = "cancelled"
                                break
                            event("rendering", index=index, text=sentence)
                            audio, info = narrator.preview(sentence, VOICES["v4-meng"], audio_work, reference)
                            if (job / "cancel").exists():
                                result["status"] = "cancelled"
                                break
                            item = {"index": index, **info}
                            send_audio(stream, item, audio)
                            result["segments"].append(item)
                            write_json(job / "result.json", result)
                            event("preview_ready", index=index)
                        else:
                            result["status"] = "complete"
                result["elapsed_seconds"] = time.perf_counter() - started
            write_json(job / "result.json", result)
            event("finished", status=result["status"])
            return 0 if result["status"] == "complete" else 130
        except Exception as error:
            result.update(status="failed", error=str(error), traceback=traceback.format_exc())
            write_json(job / "result.json", result)
            event("failed", error=str(error))
            return 1


def run_request(request_path: Path):
    request_path = request_path.resolve(strict=True)
    job = request_path.parent
    request = json.loads(request_path.read_text(encoding="utf-8"))
    if request.get("mode") == "preview":
        return run_preview_request(request, job)
    runtime = Path(request["runtime"]).resolve(strict=True)
    output = Path(request["output"]).resolve()
    events_file = (job / "progress.jsonl").open("w", encoding="utf-8")
    result = {"status": "initializing", "files": [], "worker_pid": os.getpid(),
        "created": datetime.now().astimezone().isoformat(), "voice": "v4-meng", "output": str(output)}
    started = time.perf_counter()
    def event(kind, **data):
        events_file.write(json.dumps({"event": kind, **data}, ensure_ascii=False) + "\n")
        events_file.flush()
    try:
        sentences = split_text(request["text"])
        if not sentences:
            raise ValueError("请输入至少一句可朗读的文字。")
        output.mkdir(parents=True, exist_ok=True)
        # Prepare the destination before loading a large native bank.
        test_path = output / (".write-test-" + request["id"])
        test_path.write_bytes(b"")
        test_path.unlink()
        registry = job / "registry"
        registry.mkdir()
        audio_work = job / "audio_work"
        clips = audio_work / "clips"
        clips.mkdir(parents=True)
        from portable_runtime import PortableRegistry
        from narration_engine import NarrationEngine, merge_sentences
        from mandarin_prosody import SpeechOptions
        from voice_config import VOICES
        prosody = request.get("prosody", "reference")
        options = SpeechOptions(rate=float(request.get("rate", 1))) if prosody == "rules" else SpeechOptions()
        options.validate()
        reference = dict(request.get("reference", {}))
        reference["rate"] = float(request.get("rate", reference.get("rate", 1)))
        result["prosody"], result["reference_requested"] = prosody, reference
        used = set()
        result["total"] = len(sentences)
        write_json(job / "result.json", result)
        event("initializing", total=len(sentences))
        with (job / "native.jsonl").open("w", encoding="utf-8") as log_file:
            def log(kind, **data):
                log_file.write(json.dumps({"event": kind, **data}, ensure_ascii=False) + "\n")
                log_file.flush()
            with PortableRegistry(runtime, registry):
                os.chdir(runtime / "engine")
                with NarrationEngine(runtime / "engine", runtime / "explib", None, log) as narrator:
                    bank = next((b for b in narrator.banks if b["compID"] == VOICES["v4-meng"]), None)
                    if bank is None or not Path(bank["path"]).resolve().is_relative_to(runtime):
                        raise RuntimeError("绿色包内的 V4 萌声库未能独立加载。")
                    result["bank_path"] = bank["path"]
                    result["status"] = "rendering"
                    result["initialization_seconds"] = time.perf_counter() - started
                    event("ready")
                    for index, sentence in enumerate(sentences):
                        if (job / "cancel").exists():
                            result["status"] = "cancelled"
                            break
                        event("rendering", index=index, text=sentence)
                        native = narrator.render(sentence, VOICES["v4-meng"], options, clips / f"{index:04d}.wav",
                            prosody=prosody, reference_options=reference if prosody == "reference" else None)
                        target = publish_audio(Path(native["file"]), sentence, output, used)
                        item = {"index": index, "text": sentence, **native, "file": str(target), "filename": target.name}
                        result["files"].append(item)
                        write_json(job / "result.json", result)
                        event("sentence", **item)
                    else:
                        if request.get("combine"):
                            temporary = audio_work / "combined.wav"
                            combined = merge_sentences(result["files"], temporary, 0)
                            target = publish_audio(temporary, "整篇旁白", output, used)
                            result["combined"] = {**combined, "file": str(target), "filename": target.name}
                        result["status"] = "complete"
                    result["modules"] = narrator.module_evidence()
        result["elapsed_seconds"] = time.perf_counter() - started
        write_json(job / "result.json", result)
        event("finished", status=result["status"], elapsed_seconds=result["elapsed_seconds"], count=len(result["files"]))
        return 0 if result["status"] == "complete" else 130
    except Exception as error:
        result.update(status="failed", error=str(error), traceback=traceback.format_exc(), elapsed_seconds=time.perf_counter() - started)
        write_json(job / "result.json", result)
        event("failed", error=str(error), count=len(result["files"]))
        return 1
    finally:
        events_file.close()
        # Native DLLs may retain read handles to a private hive until process
        # exit. The parent cleans only this job's registry/audio directories.
