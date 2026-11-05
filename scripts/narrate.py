"""CLI narration tool: one engine per batch, one WAV per sentence, merged audio."""

import argparse
from contextlib import ExitStack
from dataclasses import asdict
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import subprocess
import shutil
import sys
import threading
import time
import traceback
import uuid

if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from runtime_paths import app_root, default_runtime
ROOT = app_root()
from narration_text import make_srt, read_text, safe_label, split_text
from desktop_export import sentence_filename
from voice_config import DEFAULT_VOICE, VOICES
from reference_synthesis import reference_settings
from reference_rules.prosody import STYLE_PRESETS


def parser_for_cli():
    parser = argparse.ArgumentParser(description="命令行生成配音旁白：V4 萌、完整参考源码调声，每句 WAV + 整篇 WAV。")
    parser.add_argument("inputs", nargs="*", type=Path, help="一个或多个 TXT 文稿")
    parser.add_argument("--text", help="直接输入旁白文字")
    parser.add_argument("--request-json", type=Path, help="UTF-8 JSON：text、voice、style、options，适合角色扮演 API 调用")
    parser.add_argument("--input-dir", type=Path, help="批量处理文件夹中的 TXT")
    parser.add_argument("--recursive", action="store_true", help="读取子文件夹中的 TXT")
    parser.add_argument("--out", "--output-dir", dest="output_dir", type=Path, help="新的输出目录，默认按时间命名")
    parser.add_argument("--voice", choices=VOICES)
    parser.add_argument("--prosody", choices=("reference", "rules"), default="reference", help="默认完整参考源码；rules 保留原 A")
    parser.add_argument("--style", choices=STYLE_PRESETS, help="参考源码的全部风格预设")
    parser.add_argument("--split", choices=("sentence", "paragraph", "none"), default="sentence")
    parser.add_argument("--filename-mode", choices=("sentence", "indexed"), default="sentence",
        help="默认保留句子原文命名；indexed 保留旧版编号摘要命名")
    parser.add_argument("--rate", type=float, help="参考语速 0.6..1.6，未指定时使用风格预设")
    parser.add_argument("--pitch", type=float, help="参考方案的一声基准 MIDI；rules 的音高中心")
    parser.add_argument("--pitch-shift", type=int, help="整体升降调 -12..12 半音，作用于全部汉字")
    parser.add_argument("--tone-strength", type=float)
    parser.add_argument("--pause-scale", type=float)
    for tone in (2, 3, 4, 5):
        parser.add_argument(f"--tone{tone}-pitch", type=int, help=f"第 {tone} 声的独立 MIDI 基准")
    parser.add_argument("--energy", type=float, help="力度 0.4..1.8")
    parser.add_argument("--breath", type=int, help="气声 0..100")
    parser.add_argument("--vibrato", type=int, help="颤音 0..100")
    parser.add_argument("--seed", type=int, help="参考源码随机种子，固定值可复现")
    parser.add_argument("--pbs", type=int, help="弯音灵敏度 1..12")
    parser.add_argument("--flat-notes", action=argparse.BooleanOptionalAction, default=None)
    parser.add_argument("--bpm", type=float)
    parser.add_argument("--resolution", type=int)
    parser.add_argument("--numerator", type=int)
    parser.add_argument("--denominator", type=int)
    parser.add_argument("--input-mode", choices=("chinese", "pinyin"))
    parser.add_argument("--normalization", choices=("enhanced", "reference"), help="增强数字/时间识别或完全沿用参考预处理")
    parser.add_argument("--articulation", choices=("connected", "reference"), help="默认连读修正；reference 保留上一参考版的逐字包络供对照")
    parser.add_argument("--gap-ms", type=int, default=0, help="合并时额外增加的句间停顿，0..5000 毫秒")
    parser.add_argument("--raw", action="store_true", help="保留原生音量；默认固定增益匹配试听音量")
    parser.add_argument("--encoding", choices=("auto", "utf-8", "utf-8-sig", "gb18030"), default="auto")
    parser.add_argument("--lexicon", type=Path, help="专名/多音字词典 JSON")
    parser.add_argument("--dry-run", action="store_true", help="仅显示分句，不加载声库、不生成音频")
    parser.add_argument("--keep-debug", action="store_true", help="保留内部计划和原生分块 WAV")
    parser.add_argument("--timeout", type=float, default=900, help="整批超时秒数，默认 900")
    parser.add_argument("--engine-dir", type=Path)
    parser.add_argument("--expression-dir", type=Path)
    parser.add_argument("--runtime", type=Path, help="完整绿色资源目录；绿色 EXE 自动使用内置资源")
    parser.add_argument("--_worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--_run-id", help=argparse.SUPPRESS)
    return parser


REFERENCE_ARGUMENTS = ("rate", "pitch", "tone2_pitch", "tone3_pitch", "tone4_pitch", "tone5_pitch",
    "tone_strength", "pause_scale", "energy", "breath", "vibrato", "seed", "pbs", "flat_notes",
    "bpm", "resolution", "numerator", "denominator", "input_mode", "normalization", "articulation", "pitch_shift")


def prepare_arguments(args):
    values = {}
    if args.request_json:
        if args.text is not None or args.inputs or args.input_dir is not None:
            raise ValueError("--request-json 不可与其他文字输入同时使用")
        request = json.loads(args.request_json.read_text(encoding="utf-8-sig"))
        if not isinstance(request, dict) or set(request) - {"text", "voice", "style", "options"}:
            raise ValueError("JSON 仅支持 text、voice、style、options")
        args.text = request.get("text")
        if not isinstance(args.text, str):
            raise ValueError("JSON text 必须是文字")
        values = request.get("options", {})
        if not isinstance(values, dict):
            raise ValueError("JSON options 必须是对象")
        args.voice = args.voice or request.get("voice")
        args.style = args.style or request.get("style")
    args.voice = args.voice or DEFAULT_VOICE
    if args.voice not in VOICES:
        raise ValueError("Unknown requested voice")
    args.style = args.style or "read"
    values = {**values, **{name: getattr(args, name) for name in REFERENCE_ARGUMENTS if getattr(args, name) is not None}}
    options, composition = reference_settings(args.style, values)
    args.style = options.style
    args.reference_options = {**asdict(options), **composition}
    if args.runtime is None and getattr(sys, "frozen", False):
        args.runtime = default_runtime()
    if args.runtime:
        args.runtime = args.runtime.resolve(strict=True)
    args.engine_dir = args.engine_dir or (args.runtime / "engine" if args.runtime else Path(r"D:\POCALOID5ESV\Editor"))
    args.expression_dir = args.expression_dir or (args.runtime / "explib" if args.runtime else Path(r"C:\Program Files\Common Files\VOCALOID6\Explib"))


def gather_documents(args):
    modes = int(bool(args.inputs)) + int(args.text is not None) + int(args.input_dir is not None)
    if modes != 1:
        raise ValueError("请指定 TXT 文稿、--text 或 --input-dir 三种输入方式中的一种")
    if args.text is not None:
        return [{"name": "旁白", "source": "command-line", "encoding": "text", "text": args.text}]
    paths = args.inputs
    if args.input_dir is not None:
        if not args.input_dir.is_dir():
            raise ValueError(f"输入文件夹不存在：{args.input_dir}")
        paths = sorted(p for p in (args.input_dir.rglob("*") if args.recursive else args.input_dir.iterdir())
            if p.is_file() and p.suffix.lower() == ".txt")
    if not paths:
        raise ValueError("没有找到 TXT 文稿")
    documents = []
    seen = set()
    for path in paths:
        resolved = path.resolve(strict=True)
        if resolved in seen:
            continue
        seen.add(resolved)
        if not resolved.is_file():
            raise ValueError(f"不是文件：{path}")
        text, encoding = read_text(resolved, args.encoding)
        documents.append({"name": resolved.stem, "source": str(resolved), "encoding": encoding, "text": text})
    return documents


def save_json(path, value):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def record_worker_failure(output, run_id, status, error):
    """Only update the manifest owned by this worker, after it has stopped."""
    path = output / "batch.json"
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        if state.get("run_id") != run_id or state.get("status") not in ("initializing", "rendering"):
            return
        state.update(status=status, error=error)
        save_json(path, state)
    except (OSError, ValueError):
        pass


def stop_worker(process):
    if process.poll() is not None:
        return
    if sys.platform == "win32":
        # The venv python.exe is a launcher; killing only its PID can leave the
        # actual interpreter running. Stop the entire task-owned process tree.
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW)
    if process.poll() is None:
        process.kill()


def run_worker(args, documents):
    from mandarin_prosody import SpeechOptions
    from narration_engine import NarrationEngine, merge_sentences
    options = (SpeechOptions(args.rate if args.rate is not None else 1,
        (args.pitch if args.pitch is not None else 63) + (args.pitch_shift or 0),
        args.tone_strength if args.tone_strength is not None else 1, args.pause_scale if args.pause_scale is not None else 1)
        if args.prosody == "rules" else SpeechOptions())
    options.validate()
    output = args.output_dir.resolve()
    if output.suffix.lower() == ".wav":
        raise ValueError("--out 是输出目录，请不要指定为 WAV 文件名")
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise FileExistsError(f"输出目录不是空目录，为保护已有成果已停止：{output}")
    output.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    state = {"tool": "VocaloidSpeech Narrate", "status": "initializing", "worker_pid": os.getpid(), "run_id": args._run_id,
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "voice": args.voice, "voice_id": VOICES[args.voice], "prosody": args.prosody,
        "reference_options": args.reference_options if args.prosody == "reference" else None,
        "options": asdict(options), "split": args.split, "volume_match": not args.raw,
        "sample_rate": 44100, "sample_format": "PCM16", "documents": []}
    state_path = output / "batch.json"
    save_json(state_path, state)
    with (output / "run.jsonl").open("x", encoding="utf-8") as evidence:
        def log(event, **fields):
            evidence.write(json.dumps({"time_utc": datetime.now(timezone.utc).isoformat(), "event": event, **fields}, ensure_ascii=False) + "\n")
            evidence.flush()
        try:
            total = sum(len(doc["segments"]) for doc in documents)
            print(f"声库：{args.voice}  |  {'参考源码 / ' + args.style if args.prosody == 'reference' else '原 A 方案'}  |  {len(documents)} 篇 / {total} 句", flush=True)
            print(f"输出：{output}\n正在加载声库与词典…", flush=True)
            completed = 0
            with ExitStack() as stack:
                if args.runtime:
                    from portable_runtime import PortableRegistry
                    registry = output / ".registry"
                    registry.mkdir()
                    stack.enter_context(PortableRegistry(args.runtime, registry))
                narrator = stack.enter_context(NarrationEngine(args.engine_dir, args.expression_dir, args.lexicon, log))
                if not any(b["compID"] == VOICES[args.voice] and b["language_id"] == 4 for b in narrator.banks):
                    raise ValueError("所选声库未登记，请选择本机可用的中文声库")
                state["initialization_seconds"] = time.perf_counter() - started
                state["engine_initializations"] = 1
                state["status"] = "rendering"
                print(f"声库就绪（{state['initialization_seconds']:.2f} 秒），整批复用同一引擎。", flush=True)
                for doc_index, document in enumerate(documents, 1):
                    folder = output if len(documents) == 1 else output / f"{doc_index:02d}_{safe_label(document['name'])}"
                    clips = folder / "clips"
                    clips.mkdir(parents=True, exist_ok=True)
                    record = {"name": document["name"], "source": document["source"], "encoding": document["encoding"],
                        "status": "rendering", "segments": []}
                    state["documents"].append(record)
                    manifest = folder / "manifest.json"
                    used_names = set()
                    save_json(manifest, record)
                    save_json(state_path, state)
                    for sentence_index, text in enumerate(document["segments"], 1):
                        filename = (sentence_filename(text, clips, used_names) if args.filename_mode == "sentence" else
                            f"{sentence_index:03d}_{safe_label(text)}.wav")
                        target = clips / filename
                        print(f"[{completed + 1}/{total}] {text[:54]}{'…' if len(text) > 54 else ''}", flush=True)
                        result = narrator.render(text, VOICES[args.voice], options, target, not args.raw, args.keep_debug,
                            args.prosody, args.reference_options if args.prosody == "reference" else None)
                        record["segments"].append({"index": sentence_index, **result})
                        completed += 1
                        print(f"  完成 {result['duration_seconds']:.2f} 秒音频 / 用时 {result['elapsed_seconds']:.2f} 秒", flush=True)
                        for warning in result["warnings"]:
                            print(f"  提示：{warning}", flush=True)
                        log("sentence.completed", document=doc_index, sentence=sentence_index, **result)
                        save_json(manifest, record)
                        save_json(state_path, state)
                    record["combined"] = merge_sentences(record["segments"], folder / "combined.wav", args.gap_ms)
                    (folder / "combined.srt").write_text(make_srt(record["segments"]), encoding="utf-8-sig")
                    record["status"] = "complete"
                    save_json(manifest, record)
                    print(f"整篇合并：{record['combined']['file']}（{record['combined']['duration_seconds']:.2f} 秒）", flush=True)
                state["loaded_modules"] = narrator.module_evidence()
                if not any(Path(p).name.lower() == "dse_dft.dll" for p in state["loaded_modules"]):
                    raise RuntimeError("原生合成模块未加载")
            state.update(status="complete", sentence_count=completed, elapsed_seconds=time.perf_counter() - started)
            save_json(state_path, state)
            print(f"\n完成：{completed} 句，用时 {state['elapsed_seconds']:.2f} 秒。结果清单：{state_path}", flush=True)
            return 0
        except Exception as error:
            state.update(status="failed", error=str(error), elapsed_seconds=time.perf_counter() - started)
            save_json(state_path, state)
            log("failed", error=str(error), traceback=traceback.format_exc())
            print(f"生成停止：{error}\n已完成的片段保留在：{output}", file=sys.stderr, flush=True)
            return 1


def main():
    parser = parser_for_cli()
    args = parser.parse_args()
    if not 0 <= args.gap_ms <= 5000 or not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("gap-ms 应为 0..5000，timeout 必须是大于 0 的有限数值")
    try:
        prepare_arguments(args)
        documents = gather_documents(args)
        for document in documents:
            document["segments"] = split_text(document["text"], args.split)
            if not document["segments"]:
                raise ValueError(f"{document['name']} 没有可朗读的句子")
    except (OSError, UnicodeError, ValueError) as error:
        parser.error(str(error))
    if args.dry_run:
        for document in documents:
            print(f"{document['name']}：{len(document['segments'])} 句")
            for i, sentence in enumerate(document["segments"], 1):
                print(f"  {i:03d} {sentence}")
        print("仅显示分句；未加载声库或生成音频。")
        return 0
    if args.output_dir is None:
        args.output_dir = ROOT / "outputs" / ("narration-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
    if args._worker:
        try:
            return run_worker(args, documents)
        except (OSError, ValueError) as error:
            print(str(error), file=sys.stderr)
            return 1
    run_id = uuid.uuid4().hex
    command = ([sys.executable] if getattr(sys, "frozen", False) else [sys.executable, "-X", "utf8", str(Path(__file__).resolve())])
    command += [*sys.argv[1:], "--_worker", "--_run-id", run_id]
    command += ["--out", str(args.output_dir.resolve())]
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        encoding="utf-8", errors="replace", bufsize=1,
        creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0)
    timed_out = threading.Event()
    def stop_on_timeout():
        if process.poll() is None:
            timed_out.set()
            stop_worker(process)
    timer = threading.Timer(args.timeout, stop_on_timeout)
    timer.daemon = True
    timer.start()
    try:
        for line in process.stdout:
            print(line, end="", flush=True)
        result = process.wait()
        if timed_out.is_set():
            record_worker_failure(args.output_dir, run_id, "timed_out", "整批任务超时")
            print("整批任务超时，已停止合成进程。已完成片段仍保留。", file=sys.stderr)
            return 124
        if result:
            record_worker_failure(args.output_dir, run_id, "failed", f"合成进程异常退出：{result}")
        return result
    except KeyboardInterrupt:
        stop_worker(process)
        process.wait()
        record_worker_failure(args.output_dir, run_id, "cancelled", "用户按 Ctrl+C 停止")
        print("\n已停止。已完成的片段仍保留。", file=sys.stderr)
        return 130
    finally:
        timer.cancel()
        process.stdout.close()
        # Private hive handles can stay cached in native DLLs until child exit.
        state_path = args.output_dir / "batch.json"
        try:
            own = json.loads(state_path.read_text(encoding="utf-8")).get("run_id") == run_id
            registry = (args.output_dir / ".registry").resolve()
            if own and registry.parent == args.output_dir.resolve() and registry.is_dir():
                shutil.rmtree(registry)
        except (OSError, ValueError):
            pass


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
