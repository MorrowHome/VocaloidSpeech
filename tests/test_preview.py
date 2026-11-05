import ctypes as C
from ctypes import wintypes as W
import gc
import io
from pathlib import Path
import queue
import struct
import sys
import threading
import tkinter as tk
import unittest
from unittest.mock import Mock
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from preview_transport import send_audio, receive_audio, MAX_AUDIO
from memory_playback import MemoryWavePlayer, WaveHeader, WaveFormat
from desktop_ui import NarratorApp


def test_audio():
    stream = io.BytesIO()
    with wave.open(stream, "wb") as wav:
        wav.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
        wav.writeframes(struct.pack("<4h", 100, -200, 300, -400))
    return stream.getvalue()


class FakeDriver:
    def __init__(self):
        self.calls = []
        self.header = None

    def waveOutOpen(self, output, *args):
        C.cast(output, C.POINTER(W.HANDLE)).contents.value = 123
        self.calls.append("open")
        return 0

    def waveOutPrepareHeader(self, handle, header, size):
        self.header = C.cast(header, C.POINTER(WaveHeader)).contents
        self.calls.append("prepare")
        return 0

    def waveOutWrite(self, *args):
        self.calls.append("write")
        return 0

    def waveOutReset(self, handle):
        self.header.flags |= 1
        self.calls.append("reset")
        return 0

    def waveOutUnprepareHeader(self, *args):
        self.calls.append("unprepare")
        return 0

    def waveOutClose(self, handle):
        self.calls.append("close")
        return 0


class PreviewTests(unittest.TestCase):
    def test_pipe_preserves_multiple_audio_packets_and_rejects_truncation(self):
        pipe = io.BytesIO()
        send_audio(pipe, {"index": 0, "text": "你好。"}, test_audio())
        send_audio(pipe, {"index": 1, "text": "再见。"}, test_audio())
        data = pipe.getvalue()
        reader = io.BytesIO(data)
        self.assertEqual(receive_audio(reader)[0]["text"], "你好。")
        self.assertEqual(receive_audio(reader)[1], test_audio())
        self.assertIsNone(receive_audio(reader))
        with self.assertRaises(EOFError):
            receive_audio(io.BytesIO(data[:20]))
        with self.assertRaises(ValueError):
            receive_audio(io.BytesIO(struct.pack("<II", 1, MAX_AUDIO + 1)))

    def test_playback_retains_pcm_until_driver_completion_or_explicit_stop(self):
        self.assertEqual(C.sizeof(WaveFormat), 18)
        self.assertEqual(C.sizeof(WaveHeader), 48 if C.sizeof(C.c_void_p) == 8 else 32)
        driver = FakeDriver()
        player = MemoryWavePlayer(driver)
        player.play(test_audio())
        gc.collect()
        self.assertTrue(player.is_playing())
        self.assertEqual(C.string_at(driver.header.data, driver.header.length), struct.pack("<4h", 100, -200, 300, -400))
        player.stop()
        self.assertEqual(driver.calls[-3:], ["reset", "unprepare", "close"])
        self.assertFalse(player.is_playing())
        player.play(test_audio())
        player.header.flags |= 1
        self.assertFalse(player.is_playing())
        self.assertIsNone(player.buffer)

    def test_selected_text_preview_needs_no_export_path_and_keeps_exported_list(self):
        app = NarratorApp.__new__(NarratorApp)
        app.process = app.resource_error = app.preview_timer = None
        app.text = Mock()
        app.text.get.return_value = "只试听这一句。"
        app.files = {"0": {"file": "existing.wav"}}
        app.stop_playing = Mock()
        app._launch_request = Mock()
        # Deliberately no output StringVar: preview must not require one.
        app.listen_text()
        app._launch_request.assert_called_once_with({"text": "只试听这一句。"}, "preview")
        self.assertEqual(app.files["0"]["file"], "existing.wav")

    def test_all_text_preview_and_cancelled_receiver_do_not_block_a_full_queue(self):
        app = NarratorApp.__new__(NarratorApp)
        app.process = app.resource_error = app.preview_timer = None
        app.text = Mock()
        app.text.get.side_effect = [tk.TclError("no selection"), "你好。再见。"]
        app.stop_playing = Mock()
        app._launch_request = Mock()
        app.listen_text()
        self.assertEqual(app.preview_total, 2)
        packet = io.BytesIO()
        send_audio(packet, {"index": 0}, test_audio())
        packet.seek(0)
        audio = queue.Queue(maxsize=1)
        audio.put("full")
        cancelled, done = threading.Event(), threading.Event()
        thread = threading.Thread(target=NarratorApp._receive_preview,
            args=(packet, audio, queue.Queue(), cancelled, done), daemon=True)
        thread.start()
        cancelled.set()
        thread.join(timeout=1)
        self.assertTrue(done.is_set())

    def test_audio_error_does_not_keep_postponing_the_stop_deadline(self):
        app = NarratorApp.__new__(NarratorApp)
        app.preview_errors = queue.Queue()
        app.preview_errors.put("device error")
        app.preview_failure = None
        app.preview_cancel = threading.Event()
        app.memory_player = None
        app.cancel = Mock(side_effect=app.preview_cancel.set)
        app._pump_preview()
        app._pump_preview()
        app.cancel.assert_called_once()


if __name__ == "__main__":
    unittest.main()
