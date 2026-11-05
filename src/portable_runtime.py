"""Process-local bank discovery for a bundled runtime; no system registration.

Bank registration metadata comes from the existing local installation. The
adapter never patches the engine or writes to the user's system registry.
"""

import ctypes as C
import json
from pathlib import Path
import winreg


class PortableRegistry:
    def __init__(self, runtime: Path, work: Path):
        self.runtime, self.work = runtime.resolve(strict=True), work.resolve(strict=True)
        self.handles, self.overridden = [], []

    def __enter__(self):
        api = C.WinDLL("advapi32", use_last_error=True)
        self.override = api.RegOverridePredefKey
        self.override.argtypes, self.override.restype = [C.c_void_p, C.c_void_p], C.c_long
        load = api.RegLoadAppKeyW
        load.argtypes = [C.c_wchar_p, C.POINTER(C.c_void_p), C.c_uint32, C.c_uint32, C.c_uint32]
        load.restype = C.c_long
        self.close_key = api.RegCloseKey
        self.close_key.argtypes, self.close_key.restype = [C.c_void_p], C.c_long
        try:
            for predefined, filename in ((winreg.HKEY_LOCAL_MACHINE, "machine.hiv"), (winreg.HKEY_CURRENT_USER, "user.hiv")):
                handle = C.c_void_p()
                result = load(str(self.work / filename), C.byref(handle), winreg.KEY_ALL_ACCESS, 1, 0)
                if result:
                    raise C.WinError(result)
                self.handles.append(handle)
                if predefined == winreg.HKEY_LOCAL_MACHINE:
                    registration = json.loads((self.runtime / "bank.json").read_text(encoding="utf-8"))
                    path = self.runtime / "voice" / registration["comp_id"]
                    if not path.is_dir():
                        raise FileNotFoundError("绿色包内缺少声库数据")
                    with winreg.CreateKeyEx(int(handle.value), registration["registry_key"], 0, winreg.KEY_ALL_ACCESS) as key:
                        winreg.SetValueEx(key, "NAME", 0, winreg.REG_SZ, registration["name"])
                        winreg.SetValueEx(key, "PATH", 0, winreg.REG_SZ, str(self.runtime / "voice") + "\\")
                        winreg.SetValueEx(key, "INSTALLED", 0, winreg.REG_DWORD, 1)
                        for name, value in registration.get("installation_metadata", {}).items():
                            if name not in ("DRP", "TIME"):
                                raise ValueError("Unsupported portable installation metadata")
                            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)
                        with winreg.CreateKeyEx(key, "KEYS") as parameters:
                            default = registration.get("bank_default_parameter")
                            if default:
                                winreg.SetValueEx(parameters, "default", 0, winreg.REG_SZ, default)
                result = self.override(C.c_void_p(int(predefined)), handle)
                if result:
                    raise C.WinError(result)
                self.overridden.append(predefined)
            return self
        except BaseException:
            self.__exit__()
            raise

    def __exit__(self, *args):
        for predefined in reversed(self.overridden):
            self.override(C.c_void_p(int(predefined)), None)
        self.overridden.clear()
        for handle in reversed(self.handles):
            self.close_key(handle)
        self.handles.clear()
