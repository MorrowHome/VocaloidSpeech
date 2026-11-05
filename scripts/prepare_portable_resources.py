"""Copy this machine's existing runtime and V4 Meng into a local portable tree."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import time
import winreg

ENGINE = Path(r"D:\POCALOID5ESV\Editor")
EXPRESSION = Path(r"C:\Program Files\Common Files\VOCALOID6\Explib")
VOICE = Path(r"E:\VocaloidLib\LuoTianyiV4_CHN\BK8H76TAEHXWSKDB")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    destination = args.out.resolve()
    if destination.exists() and any(destination.iterdir()):
        parser.error("Use a new or empty resource directory")
    started = time.perf_counter()
    files = [(ENGINE / name, Path("engine") / name) for name in (
        "vdm.dll", "vsm.dll", "dse.dll", "DSE_DFT.dll", "DRS.dll", "S5API.dll", "vsq3.xsd", "vsq4.xsd")]
    files += [(EXPRESSION / name, Path("explib") / name) for name in ("expa2.ddb", "expa2.ddi", "VQM.vdb")]
    files += [(path, Path("voice") / VOICE.name / path.name) for path in sorted(VOICE.iterdir()) if path.suffix in (".ddb", ".ddi", ".vvd")]
    # App-local VC++ runtime, so the user does not need a separate installer.
    for name in ("msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll", "msvcp140_1.dll", "msvcp140_2.dll"):
        system_path = Path(r"C:\Windows\System32") / name
        if system_path.exists():
            files.append((system_path, Path("engine") / name))
    entries = []
    for source, relative in files:
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        print(f"Copying {relative} ({source.stat().st_size / 1e6:.1f} MB)", flush=True)
        digest = hashlib.sha256()
        with source.open("rb") as original, target.open("xb") as copied:
            while block := original.read(4 * 1024 * 1024):
                copied.write(block)
                digest.update(block)
        shutil.copystat(source, target)
        if target.stat().st_size != source.stat().st_size:
            raise RuntimeError(f"Incomplete copy: {target}")
        entries.append({"file": relative.as_posix(), "bytes": target.stat().st_size, "sha256": digest.hexdigest()})
    bank = {"comp_id": VOICE.name, "name": "VOCALOID4 Library (LuoTianyi_V4_Meng)",
        "registry_key": r"SOFTWARE\WOW6432Node\VOCALOID4\DATABASE\BK8H76TAEHXWSKDB"}
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, bank["registry_key"]) as registration:
        bank["installation_metadata"] = {name: winreg.QueryValueEx(registration, name)[0] for name in ("DRP", "TIME")}
        # Preserve only the installer's default bank parameter, never enumerate
        # named user/product keys or copy system activation stores.
        with winreg.OpenKey(registration, "KEYS") as parameters:
            bank["bank_default_parameter"] = winreg.QueryValueEx(parameters, "default")[0]
    (destination / "bank.json").write_text(json.dumps(bank, indent=2), encoding="utf-8")
    (destination / "files.json").write_text(json.dumps({"files": entries, "copy_seconds": time.perf_counter() - started}, indent=2), encoding="utf-8")
    print(f"Prepared {sum(item['bytes'] for item in entries) / 1e9:.2f} GB", flush=True)


if __name__ == "__main__":
    main()
