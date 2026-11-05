"""Diagnostic only: transparently log VDM registry paths, never change results."""

import ctypes as C
import json
from pathlib import Path
import sys
import tempfile
import pefile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from portable_runtime import PortableRegistry
from native_engine import NativeEngine

runtime = (ROOT / "outputs/portable-resource-stage").resolve()
events, callbacks = [], []
paths = {0x80000002: "HKLM", 0xffffffff80000002: "HKLM", 0x80000001: "HKCU", 0xffffffff80000001: "HKCU"}
advapi = C.WinDLL("advapi32")
kernel = C.WinDLL("kernel32")
kernel.VirtualProtect.argtypes = [C.c_void_p, C.c_size_t, C.c_uint32, C.POINTER(C.c_uint32)]
kernel.VirtualProtect.restype = C.c_int


def install_trace(lib):
    image = pefile.PE(str(runtime / "engine/vdm.dll"))
    for library in image.DIRECTORY_ENTRY_IMPORT:
        if library.dll.lower() != b"advapi32.dll":
            continue
        for entry in library.imports:
            name = entry.name.decode()
            if name not in ("RegOpenKeyExW", "RegOpenKeyExA", "RegQueryValueExW", "RegQueryValueExA"):
                continue
            wide = name.endswith("W")
            string = C.c_wchar_p if wide else C.c_char_p
            if name.startswith("RegOpen"):
                signature = C.WINFUNCTYPE(C.c_long, C.c_void_p, string, C.c_uint32, C.c_uint32, C.POINTER(C.c_void_p))
                original = getattr(advapi, name)
                original.argtypes, original.restype = signature._argtypes_, C.c_long
                def traced(key, subkey, options, access, output, original=original, name=name):
                    result = original(key, subkey, options, access, output)
                    sub = subkey.decode(errors="replace") if isinstance(subkey, bytes) else subkey
                    path = paths.get(key, hex(key or 0)) + "\\" + str(sub)
                    if not result:
                        paths[output[0]] = path
                    events.append({"api": name, "path": path, "access": access, "result": result})
                    return result
            else:
                signature = C.WINFUNCTYPE(C.c_long, C.c_void_p, string, C.c_void_p, C.c_void_p, C.c_void_p, C.c_void_p)
                original = getattr(advapi, name)
                original.argtypes, original.restype = signature._argtypes_, C.c_long
                def traced(key, value, reserved, value_type, data, size, original=original, name=name):
                    result = original(key, value, reserved, value_type, data, size)
                    label = value.decode(errors="replace") if isinstance(value, bytes) else value
                    events.append({"api": name, "path": paths.get(key, hex(key or 0)), "value_name": label, "result": result})
                    return result
            callback = signature(traced)
            callbacks.append(callback)
            address = lib._handle + entry.address - image.OPTIONAL_HEADER.ImageBase
            previous = C.c_uint32()
            if not kernel.VirtualProtect(address, C.sizeof(C.c_void_p), 0x04, C.byref(previous)):
                raise C.WinError()
            C.c_void_p.from_address(address).value = C.cast(callback, C.c_void_p).value
            ignored = C.c_uint32()
            kernel.VirtualProtect(address, C.sizeof(C.c_void_p), previous.value, C.byref(ignored))


with tempfile.TemporaryDirectory(prefix="portable-trace-") as directory:
    with PortableRegistry(runtime, Path(directory)):
        engine = NativeEngine(runtime / "engine", runtime / "explib")
        install_trace(engine.vdm)
        try:
            engine.initialize()
        except Exception as error:
            events.append({"error": str(error)})
        finally:
            engine.close()
(ROOT / "outputs/portable-discovery-trace.json").write_text(json.dumps(events, ensure_ascii=False, indent=2), encoding="utf-8")
for item in events:
    print(json.dumps(item, ensure_ascii=False))
