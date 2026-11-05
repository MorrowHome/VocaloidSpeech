"""Nonblocking WinMM PCM playback with an owned buffer and explicit stop."""

import ctypes as C
from ctypes import wintypes as W
import io
import wave


class WaveFormat(C.Structure):
    _pack_ = 2
    _fields_ = [("tag", W.WORD), ("channels", W.WORD), ("rate", W.DWORD),
        ("bytes_per_second", W.DWORD), ("alignment", W.WORD), ("bits", W.WORD), ("extra", W.WORD)]


class WaveHeader(C.Structure):
    _fields_ = [("data", C.c_void_p), ("length", W.DWORD), ("recorded", W.DWORD),
        ("user", C.c_size_t), ("flags", W.DWORD), ("loops", W.DWORD),
        ("next", C.c_void_p), ("reserved", C.c_size_t)]


class MemoryWavePlayer:
    def __init__(self, api=None):
        self.api = api if api is not None else C.WinDLL("winmm")
        self.handle = W.HANDLE()
        self.buffer = self.header = None
        if api is None:
            signatures = {
                "waveOutOpen": [C.POINTER(W.HANDLE), W.UINT, C.POINTER(WaveFormat), C.c_size_t, C.c_size_t, W.DWORD],
                "waveOutPrepareHeader": [W.HANDLE, C.POINTER(WaveHeader), W.UINT],
                "waveOutWrite": [W.HANDLE, C.POINTER(WaveHeader), W.UINT],
                "waveOutReset": [W.HANDLE],
                "waveOutUnprepareHeader": [W.HANDLE, C.POINTER(WaveHeader), W.UINT],
                "waveOutClose": [W.HANDLE],
            }
            for name, args in signatures.items():
                function = getattr(self.api, name)
                function.argtypes, function.restype = args, W.UINT

    @staticmethod
    def _check(code):
        if code:
            raise RuntimeError(f"无法播放试听音频，请检查 Windows 音频输出设备（{code}）。")

    def play(self, audio):
        self.stop()
        with wave.open(io.BytesIO(audio), "rb") as source:
            if (source.getnchannels(), source.getsampwidth(), source.getframerate(), source.getcomptype()) != (1, 2, 44100, "NONE"):
                raise ValueError("试听需要 44.1 kHz 单声道 PCM16 音频。")
            frames = source.getnframes()
            pcm = source.readframes(frames)
            if not frames or len(pcm) != frames * 2:
                raise ValueError("试听音频为空或不完整。")
        format_data = WaveFormat(1, 1, 44100, 88200, 2, 16, 0)
        self._check(self.api.waveOutOpen(C.byref(self.handle), 0xffffffff, C.byref(format_data), 0, 0, 0))
        self.buffer = C.create_string_buffer(pcm)
        self.header = WaveHeader(data=C.cast(self.buffer, C.c_void_p), length=len(pcm))
        prepared = False
        try:
            self._check(self.api.waveOutPrepareHeader(self.handle, C.byref(self.header), C.sizeof(self.header)))
            prepared = True
            self._check(self.api.waveOutWrite(self.handle, C.byref(self.header), C.sizeof(self.header)))
        except Exception:
            if prepared:
                self.api.waveOutUnprepareHeader(self.handle, C.byref(self.header), C.sizeof(self.header))
            self.api.waveOutClose(self.handle)
            self.handle = W.HANDLE()
            self.buffer = self.header = None
            raise

    def is_playing(self):
        if not self.handle:
            return False
        if self.header.flags & 1:  # WHDR_DONE
            self.stop()
            return False
        return True

    def stop(self):
        if not self.handle:
            return
        # Keep both ctypes objects alive until the driver has released them.
        self._check(self.api.waveOutReset(self.handle))
        self._check(self.api.waveOutUnprepareHeader(self.handle, C.byref(self.header), C.sizeof(self.header)))
        self._check(self.api.waveOutClose(self.handle))
        self.handle = W.HANDLE()
        self.buffer = self.header = None
