"""Bounded binary audio packets over the hidden worker's anonymous pipe."""

from contextlib import contextmanager
import ctypes as C
import json
import os
import struct
import sys

MAX_HEADER = 64 * 1024
MAX_AUDIO = 64 * 1024 * 1024


def send_audio(stream, metadata, audio):
    header = json.dumps(metadata, ensure_ascii=False).encode("utf-8")
    if not 0 < len(header) <= MAX_HEADER or not 0 < len(audio) <= MAX_AUDIO:
        raise ValueError("试听片段超出传输限制，请把长句分段。")
    stream.write(struct.pack("<II", len(header), len(audio)))
    stream.write(header)
    stream.write(audio)
    stream.flush()


def _read_exact(stream, size):
    data = bytearray()
    while len(data) < size:
        chunk = stream.read(size - len(data))
        if not chunk:
            raise EOFError("试听音频传输中断。")
        data.extend(chunk)
    return bytes(data)


def receive_audio(stream):
    first = stream.read(1)
    if not first:
        return None
    header_size, audio_size = struct.unpack("<II", first + _read_exact(stream, 7))
    if not 0 < header_size <= MAX_HEADER or not 0 < audio_size <= MAX_AUDIO:
        raise ValueError("试听音频数据长度无效。")
    metadata = json.loads(_read_exact(stream, header_size).decode("utf-8"))
    if not isinstance(metadata, dict):
        raise ValueError("试听音频信息无效。")
    return metadata, _read_exact(stream, audio_size)


@contextmanager
def worker_audio_output():
    """pythonw/PyInstaller windowed builds have sys.stdout=None, even with PIPE.

    Duplicate the inherited Win32 pipe instead of relying on the GUI CRT's
    missing stdout file descriptor. Do not close the original standard handle.
    """
    if sys.stdout is not None and hasattr(sys.stdout, "buffer"):
        yield sys.stdout.buffer
        return
    import msvcrt
    from ctypes import wintypes as W
    kernel = C.WinDLL("kernel32", use_last_error=True)
    kernel.GetStdHandle.argtypes, kernel.GetStdHandle.restype = [W.DWORD], W.HANDLE
    kernel.GetCurrentProcess.argtypes, kernel.GetCurrentProcess.restype = [], W.HANDLE
    kernel.DuplicateHandle.argtypes = [W.HANDLE, W.HANDLE, W.HANDLE, C.POINTER(W.HANDLE), W.DWORD, W.BOOL, W.DWORD]
    kernel.DuplicateHandle.restype = W.BOOL
    original = kernel.GetStdHandle(W.DWORD(-11))
    current, duplicate = kernel.GetCurrentProcess(), W.HANDLE()
    if not original or original == C.c_void_p(-1).value or not kernel.DuplicateHandle(current, original, current, C.byref(duplicate), 0, False, 2):
        raise OSError("无法建立试听音频通道。")
    descriptor = msvcrt.open_osfhandle(duplicate.value, os.O_BINARY | os.O_WRONLY)
    with os.fdopen(descriptor, "wb") as stream:
        yield stream
