"""Validate a real hidden preview worker without exporting or playing a WAV."""

import argparse
import ctypes as C
from ctypes import wintypes as W
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from audio_evidence import inspect_pcm16
from preview_transport import receive_audio


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--check-playback", action="store_true", help="Queue real audio on a paused WinMM device, then stop; produces no sound")
    parser.add_argument("--pitch-shift", type=int, default=0)
    parser.add_argument("--energy", type=float, default=1.25)
    args = parser.parse_args()
    executable = args.exe.resolve(strict=True) if args.exe else Path(sys.executable).with_name("pythonw.exe")
    runtime = executable.parent / "runtime" if args.exe else ROOT / "outputs/portable-resource-stage"
    env = dict(os.environ)
    windows = Path(os.environ.get("SYSTEMROOT", r"C:\Windows"))
    env["PATH"] = str(windows / "System32") + ";" + str(windows)
    for key in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV"):
        env.pop(key, None)
    with tempfile.TemporaryDirectory(prefix="vocaloid-preview-validation-") as directory:
        work = Path(directory)
        request = {"id": work.name, "mode": "preview", "runtime": str(runtime),
            "text": "你好，我是洛天依。你准备好了吗？", "rate": 1.,
            "reference": {"articulation": "connected", "pitch_shift": args.pitch_shift, "energy": args.energy}}
        path = work / "request.json"
        path.write_text(json.dumps(request, ensure_ascii=False), encoding="utf-8")
        command = [str(executable)]
        if not args.exe:
            command.append(str(ROOT / "scripts/desktop_app.py"))
        command.extend(["--worker", str(path)])
        completed = subprocess.run(command, cwd=str(windows), env=env, capture_output=True,
            timeout=45, creationflags=subprocess.CREATE_NO_WINDOW)
        result = json.loads((work / "result.json").read_text(encoding="utf-8"))
        if completed.returncode or result["status"] != "complete":
            raise RuntimeError(result.get("error", completed.stderr.decode(errors="replace")[-500:]))
        assert result["files"] == [] and result["exported"] is False
        assert Path(result["bank_path"]).resolve().is_relative_to(runtime.resolve())
        assert not list(work.rglob("*.wav")), "Preview created an application WAV file"
        stream, packets, first_audio = io.BytesIO(completed.stdout), [], None
        while (packet := receive_audio(stream)) is not None:
            info, audio = packet
            if first_audio is None:
                first_audio = audio
            stats = inspect_pcm16(audio)
            assert info["exported"] is False and "file" not in info
            assert info["voice_id"] == "BK8H76TAEHXWSKDB"
            assert info["composition"]["pitch_shift"] == args.pitch_shift
            assert info["reference_options"]["energy"] == args.energy
            assert stats["clipped_samples"] == 0
            packets.append({"index": info["index"], "text": info["text"],
                "bytes": len(audio), "duration_seconds": stats["duration_seconds"], "pcm_sha256": stats["pcm_sha256"]})
        assert len(packets) == 2 and [p["index"] for p in packets] == [0, 1]
        playback = {"checked": False}
        if args.check_playback:
            from memory_playback import MemoryWavePlayer
            device = MemoryWavePlayer().api
            device.waveOutPause.argtypes, device.waveOutPause.restype = [W.HANDLE], W.UINT
            class PausedDevice:
                def __getattr__(self, name):
                    return getattr(device, name)
                def waveOutWrite(self, handle, *arguments):
                    MemoryWavePlayer._check(device.waveOutPause(handle))
                    return device.waveOutWrite(handle, *arguments)
            player = MemoryWavePlayer(PausedDevice())
            try:
                player.play(first_audio)
                assert player.is_playing()
            finally:
                player.stop()
            assert not player.is_playing()
            playback = {"checked": True, "real_PCM_queued_on_paused_device": True,
                "stop_released_buffer": True, "audible_acceptance": False}
        native = [json.loads(line) for line in (work / "native.jsonl").read_text(encoding="utf-8").splitlines()]
        windows_evidence = next(r for r in native if r["event"] == "runtime.windows")
        assert not windows_evidence["visible_worker_windows"]
        evidence = {"executable": str(executable), "status": "passed", "cwd": str(windows),
            "PATH": "Windows system directories only", "request_has_output_path": False,
            "exported_files": [], "application_wav_files": [], "native_internal_cache": True,
            "bank_path": result["bank_path"], "visible_worker_windows": [], "audio_packets": packets,
            "playback": playback, "applied_parameters": request["reference"]}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(evidence, ensure_ascii=False))


if __name__ == "__main__":
    main()
