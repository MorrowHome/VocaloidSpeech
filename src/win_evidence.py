"""Read-only Windows evidence for the current native worker, without UI control."""

import ctypes as C
from ctypes import wintypes as W
import hashlib
import os
from pathlib import Path
import threading


def file_version(path: Path):
    version = C.WinDLL("version", use_last_error=True)
    size_fn = version.GetFileVersionInfoSizeW
    size_fn.argtypes, size_fn.restype = [W.LPCWSTR, C.POINTER(W.DWORD)], W.DWORD
    read_fn = version.GetFileVersionInfoW
    read_fn.argtypes, read_fn.restype = [W.LPCWSTR, W.DWORD, W.DWORD, C.c_void_p], W.BOOL
    query_fn = version.VerQueryValueW
    query_fn.argtypes, query_fn.restype = [C.c_void_p, W.LPCWSTR, C.POINTER(C.c_void_p), C.POINTER(W.UINT)], W.BOOL
    ignored = W.DWORD()
    size = size_fn(str(path), C.byref(ignored))
    if not size:
        return None
    data, pointer, length = C.create_string_buffer(size), C.c_void_p(), W.UINT()
    if not read_fn(str(path), 0, size, data) or not query_fn(data, "\\", C.byref(pointer), C.byref(length)):
        return None
    words = C.cast(pointer, C.POINTER(W.DWORD))
    return [words[2] >> 16, words[2] & 65535, words[3] >> 16, words[3] & 65535]


def engine_identity(engine_dir: Path):
    result = []
    for name in ("vdm.dll", "dse.dll", "vsm.dll", "DSE_DFT.dll"):
        path = (engine_dir / name).resolve(strict=True)
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        result.append({"path": str(path), "version": file_version(path), "bytes": path.stat().st_size,
            "sha256": digest})
    return result


def loaded_engine_modules(engine_dir: Path):
    kernel = C.WinDLL("kernel32", use_last_error=True)
    enum = kernel.K32EnumProcessModules
    enum.argtypes, enum.restype = [W.HANDLE, C.c_void_p, W.DWORD, C.POINTER(W.DWORD)], W.BOOL
    name = kernel.GetModuleFileNameW
    name.argtypes, name.restype = [W.HMODULE, W.LPWSTR, W.DWORD], W.DWORD
    modules, required = (W.HMODULE * 1024)(), W.DWORD()
    if not enum(W.HANDLE(-1), modules, C.sizeof(modules), C.byref(required)):
        raise C.WinError(C.get_last_error())
    if required.value > C.sizeof(modules):
        raise RuntimeError("Module evidence buffer too small")
    result = []
    for index in range(required.value // C.sizeof(W.HMODULE)):
        buffer = C.create_unicode_buffer(32768)
        if name(modules[index], buffer, len(buffer)):
            path = Path(buffer.value)
            if path.parent == engine_dir.resolve():
                result.append(str(path))
    return sorted(result)


class WindowMonitor:
    """Sample visible top-level windows owned by this worker; never send input."""

    def __init__(self):
        self.samples = 0
        self.observed = set()
        self.error = None
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._thread.join(timeout=2)
        if self._thread.is_alive():
            raise RuntimeError("Window evidence monitor did not stop")
        if self.error is not None or not self.samples:
            raise RuntimeError(f"Window evidence collection failed: {self.error}")
        return {"sample_interval_ms": 20, "samples": self.samples,
            "visible_worker_windows": sorted(self.observed),
            "scope": "sampled top-level windows belonging to the native worker"}

    def _run(self):
        try:
            self._sample_windows()
        except Exception as error:
            self.error = str(error)

    def _sample_windows(self):
        user = C.WinDLL("user32", use_last_error=True)
        callback_type = C.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
        user.EnumWindows.argtypes, user.EnumWindows.restype = [callback_type, W.LPARAM], W.BOOL
        user.IsWindowVisible.argtypes, user.IsWindowVisible.restype = [W.HWND], W.BOOL
        user.GetWindowThreadProcessId.argtypes = [W.HWND, C.POINTER(W.DWORD)]
        user.GetWindowTextW.argtypes = [W.HWND, W.LPWSTR, C.c_int]

        @callback_type
        def record(hwnd, _):
            owner = W.DWORD()
            user.GetWindowThreadProcessId(hwnd, C.byref(owner))
            if owner.value == os.getpid() and user.IsWindowVisible(hwnd):
                title = C.create_unicode_buffer(512)
                user.GetWindowTextW(hwnd, title, len(title))
                self.observed.add(title.value or "(untitled)")
            return True

        while True:
            if not user.EnumWindows(record, 0):
                raise C.WinError(C.get_last_error())
            self.samples += 1
            if self._stop.wait(0.02):
                break
