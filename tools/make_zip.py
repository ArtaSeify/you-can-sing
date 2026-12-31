"""Makes dist/YouCanSing.zip: the app with its own Python, to run on another Windows PC.

It holds no songs, scores, or settings, and no AI models; the app downloads those
the first time somebody adds a song. Run it from the main folder with
.venv/Scripts/python.exe tools/make_zip.py
"""

import json
import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "dist"
APP = OUT / "You Can Sing!"
PACKAGES = Path(sys.prefix) / "Lib" / "site-packages"
SKIP = shutil.ignore_patterns("__pycache__", "*.lib", "*.pyc", "pip", "pip-*", "pytest*", "_pytest", "Scripts")

LAUNCHER = """@echo off
cd /d "%~dp0"
set PYTHONHOME=
set PYTHONPATH=
set PYTHONNOUSERSITE=1
start "" "python\\pythonw.exe" -m youcansing
"""

START = """YOU CAN SING!

Needs Windows 10 or 11 (64-bit), about 15 GB of free space, and a microphone.
Headphones are strongly recommended.

1. Before unpacking, right-click the zip, choose Properties, tick "Unblock" if it's
   there, and press OK. Without this, Windows may stop the app's window from opening.
2. Unpack the zip into a normal folder, such as Documents. Not Program Files.
3. Double-click "You Can Sing!.bat". Windows may warn that it doesn't know the app;
   choose "More info", then "Run anyway".

The first start takes a little longer. The starter songs, scales, and lessons work
right away. The first time you add your own song, the app downloads its listening
models once (about 5 to 7 GB), so that first song takes a while.

An NVIDIA graphics card makes preparing songs much faster. It works without one.

If the window never opens on Windows 10, install Microsoft's "WebView2 Runtime".
Problems are written to data\\app.log.

Your songs and scores stay in the "data" folder. To remove the app, delete its folder.

For personal, non-commercial use: two of the models the app downloads (GAME and MMS)
don't allow commercial use. Other parts have their own licenses, in python\\Lib\\site-packages.
"""


def main():
    if APP.exists():
        shutil.rmtree(APP)
    APP.mkdir(parents=True)

    # Only files that belong to the project, never data or models.
    names = subprocess.run(
        ["git", "ls-files", "README.md", "library", "phone", "youcansing", "web"],
        cwd=HERE, capture_output=True, text=True, check=True,
    ).stdout.split("\n")  # fmt: skip
    for name in filter(None, names):
        (APP / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(HERE / name, APP / name)
    readme = APP / "README.md"
    readme.write_text(readme.read_text("utf-8").replace(".venv\\Scripts\\", "python\\"), "utf-8")
    (APP / "You Can Sing!.bat").write_text(LAUNCHER, "ascii", newline="\r\n")
    (APP / "START HERE.txt").write_text(START, "ascii", newline="\r\n")

    python = APP / "python"
    base = Path(os.path.realpath(sys.base_prefix))
    shutil.copytree(base, python, ignore=shutil.ignore_patterns("__pycache__", "include", "libs", "Scripts", "site-packages", "test"))
    shutil.copytree(PACKAGES, python / "Lib" / "site-packages", ignore=SKIP)
    shutil.rmtree(python / "Lib" / "site-packages" / "torch" / "include", ignore_errors=True)
    # Updates only replace the app's own code. This says which Python packages the copy has.
    base_number = json.loads((HERE / "youcansing" / "release.json").read_text("utf-8"))["base"]
    (python / "base.txt").write_text(str(base_number))
    # Not every PC has Microsoft's C++ runtime.
    for name in ("msvcp140", "msvcp140_1", "msvcp140_2", "msvcp140_atomic_wait", "concrt140", "vcomp140"):
        found = Path(os.environ["SystemRoot"], "System32", f"{name}.dll")
        if found.exists():
            shutil.copy2(found, python)

    if "--folder" in sys.argv:
        return print(f"Made {APP}")
    pack()


def pack():
    target = OUT / "YouCanSing.zip"
    part = target.with_suffix(".part")
    files = [p for p in APP.rglob("*") if p.is_file() and "__pycache__" not in p.parts]
    with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED, compresslevel=3) as z:
        for path in files:
            z.write(path, path.relative_to(OUT))
    part.replace(target)
    print(f"Made {target}, {target.stat().st_size / 1e9:.2f} GB, {len(files)} files")


if __name__ == "__main__":
    if "--pack" in sys.argv:
        pack()
    else:
        main()
