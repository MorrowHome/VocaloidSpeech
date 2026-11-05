"""Build a self-contained Windows folder and ZIP without installing the app."""

import argparse
import json
import math
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import zipfile
import zlib

ROOT = Path(__file__).resolve().parents[1]


def make_icon(target):
    """Code-native waveform mark, encoded as PNG-in-ICO using only stdlib."""
    size = 128
    payload = bytearray()
    heights = (27, 52, 78, 44, 27)
    for y in range(size):
        payload.append(0)
        for x in range(size):
            inside = (x - 63.5) ** 2 + (y - 63.5) ** 2 < 61 ** 2
            color = (22, 139, 133, 255) if inside else (0, 0, 0, 0)
            if inside:
                for i, height in enumerate(heights):
                    center = 36 + i * 14
                    distance = abs(y - 63.5) - height / 2 + 4
                    if (abs(x - center) <= 4 and distance <= 0) or ((x - center) ** 2 + max(0, distance) ** 2 <= 16):
                        color = (255, 255, 255, 255)
            payload.extend(color)
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(payload, 9)) + chunk(b"IEND", b"")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(struct.pack("<HHH", 0, 1, 1) + struct.pack("<BBBBHHII", 128, 128, 0, 0, 1, 32, len(png), 22) + png)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--resources", type=Path, default=ROOT / "outputs/portable-resource-stage")
    parser.add_argument("--out", type=Path, default=ROOT / "dist/天依旁白-参数修正版")
    parser.add_argument("--zip", action="store_true")
    args = parser.parse_args()
    output = args.out.resolve()
    resources = args.resources.resolve(strict=True)
    build_root = (ROOT / "outputs/desktop-build").resolve()
    build_root.mkdir(parents=True, exist_ok=True)
    staging_dist = build_root / "bin"
    if not staging_dist.resolve().is_relative_to((ROOT / "outputs").resolve()):
        raise ValueError("Unsafe build staging directory")
    make_icon(ROOT / "assets/app.ico")
    # One dependency folder, both a windowed app and a real console executable.
    spec_path = build_root / "desktop-reference.spec"
    spec = f'''from PyInstaller.utils.hooks import collect_all
from pathlib import Path
root = Path({str(ROOT)!r})
datas = [(str(root / 'assets'), 'assets'), (str(root / 'fixtures/native_abi_6_1.json'), 'fixtures'), (str(root / 'data'), 'data')]
binaries, hidden = [], ['narrate']
for package in ('jieba', 'pypinyin'):
    d, b, h = collect_all(package)
    datas += d
    binaries += b
    hidden += h
a = Analysis([str(root / 'scripts/desktop_app.py')], pathex=[str(root / 'src'), str(root / 'scripts')],
    binaries=binaries, datas=datas, hiddenimports=hidden)
pyz = PYZ(a.pure)
gui = EXE(pyz, a.scripts, [], exclude_binaries=True, name='天依旁白', console=False, icon=str(root / 'assets/app.ico'))
cli = EXE(pyz, a.scripts, [], exclude_binaries=True, name='天依旁白CLI', console=True, icon=str(root / 'assets/app.ico'))
collect = COLLECT(gui, cli, a.binaries, a.datas, name='天依旁白')
'''
    spec_path.write_text(spec, encoding="utf-8")
    command = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--distpath", str(staging_dist),
        "--workpath", str(build_root / "work"), str(spec_path)]
    subprocess.run(command, cwd=ROOT, check=True)
    output.mkdir(parents=True, exist_ok=True)
    application = staging_dist / "天依旁白"
    for child in application.iterdir():
        if child.is_dir():
            shutil.copytree(child, output / child.name, dirs_exist_ok=True)
        else:
            shutil.copy2(child, output / child.name)
    if not (output / "runtime").exists():
        shutil.copytree(resources, output / "runtime")
    else:
        # Synchronize added small assets without recopying an unchanged 4 GB DDB.
        previous_path = output / "runtime/files.json"
        previous = {e["file"]: e for e in json.loads(previous_path.read_text(encoding="utf-8"))["files"]} if previous_path.exists() else {}
        current = json.loads((resources / "files.json").read_text(encoding="utf-8"))
        for entry in current["files"]:
            target = output / "runtime" / entry["file"]
            if entry != previous.get(entry["file"]) or not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(resources / entry["file"], target)
        for name in ("bank.json", "files.json"):
            shutil.copy2(resources / name, output / "runtime" / name)
    (output / "导出音频").mkdir(exist_ok=True)
    shutil.copy2(ROOT / "Docs/DesktopQuickStart.txt", output / "使用说明.txt")
    notices = output / "licenses"
    notices.mkdir(exist_ok=True)
    shutil.copy2(ROOT / "THIRD_PARTY_NOTICES.md", notices / "THIRD_PARTY_NOTICES.md")
    shutil.copy2(ROOT / "Docs/DesktopDependencies.md", notices / "RuntimeNotes.md")
    for path in (ROOT / "licenses").glob("*"):
        if path.is_file():
            shutil.copy2(path, notices / path.name)
    for path, name in ((Path(sys.base_prefix) / "LICENSE.txt", "Python-LICENSE.txt"),
        (Path(sys.base_prefix) / "tcl/tcl8.6/license.terms", "Tcl-LICENSE.txt"),
        (Path(sys.base_prefix) / "tcl/tk8.6/license.terms", "Tk-LICENSE.txt")):
        if path.exists():
            shutil.copy2(path, notices / name)
    from importlib.metadata import distribution
    for package in ("jieba", "pypinyin", "pyinstaller"):
        dist = distribution(package)
        for file in dist.files or []:
            if "license" in file.name.lower() or "copying" in file.name.lower():
                path = Path(dist.locate_file(file))
                if path.is_file():
                    shutil.copy2(path, notices / (package + "-" + path.name))
    print(f"Portable app: {output}", flush=True)
    if args.zip:
        zip_path = output.with_name(output.name + ("" if output.name.endswith("-绿色版") else "-绿色版") + ".zip")
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1, allowZip64=True) as archive:
            for path in sorted(output.rglob("*")):
                relative = path.relative_to(output)
                if path.is_file() and relative.parts[0] not in ("data", "导出音频"):
                    archive.write(path, Path(output.name) / relative)
        print(f"ZIP: {zip_path} ({zip_path.stat().st_size / 1e9:.2f} GB)", flush=True)


if __name__ == "__main__":
    main()
