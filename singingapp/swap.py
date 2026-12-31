"""Puts a downloaded update in place once the app has closed, and starts it.

Runs on its own from a copy in .update/, because it replaces the app's code. If the
new version doesn't get its window open, the old one is put back.
"""

import ctypes
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

WORK = Path(__file__).resolve().parent
ROOT = WORK.parent
OLD, NEW = WORK / "old", WORK / "new"
STARTED = WORK / "started.txt"
CLOSE_SECONDS = 60
START_SECONDS = 180


def wait_for_exit(pid, seconds):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = ctypes.c_void_p
    handle = kernel.OpenProcess(0x100000, False, pid)  # only to wait for it
    if not handle:
        return True  # already gone
    done = kernel.WaitForSingleObject(ctypes.c_void_p(handle), int(seconds * 1000)) == 0
    kernel.CloseHandle(ctypes.c_void_p(handle))
    return done


def move(source, target):
    """Virus scanners like to hold on to new files for a moment."""
    for attempt in range(40):
        try:
            source.rename(target)
            return
        except PermissionError:
            if attempt == 39:
                raise
            time.sleep(0.25)


def swap(parts):
    """Old code out, new code in. If anything can't be moved, everything goes back."""
    OLD.mkdir()
    try:
        for part in parts:
            if (ROOT / part).exists():
                move(ROOT / part, OLD / part)
            move(NEW / part, ROOT / part)
    except OSError:
        put_back(parts)
        raise


def put_back(parts):
    for part in parts:
        if not (OLD / part).exists():
            continue
        if (ROOT / part).exists():
            (WORK / "bad").mkdir(exist_ok=True)
            move(ROOT / part, WORK / "bad" / part)
        move(OLD / part, ROOT / part)


def start():
    return subprocess.Popen([sys.executable, "-m", "singingapp"], cwd=ROOT)


def works(app, number):
    end = time.monotonic() + START_SECONDS
    while time.monotonic() < end:
        if STARTED.exists() and STARTED.read_text() == number:
            return True
        if app.poll() is not None:
            return False
        time.sleep(0.5)
    return False


def finish(**result):
    (WORK / "result.json").write_text(json.dumps(result), "utf-8")


def main():
    pid, number, name, *parts = sys.argv[1:]
    if not wait_for_exit(int(pid), CLOSE_SECONDS):
        return finish(ok=False, name=name)  # still open, so nothing was changed
    try:
        swap(parts)
    except OSError as error:
        print(error, flush=True)
        finish(ok=False, name=name)
        return start()
    finish(ok=True, name=name)
    app = start()
    if works(app, number):
        print("The new version works", flush=True)
    else:
        print("The new version didn't start; putting the old one back", flush=True)
        if app.poll() is None:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(app.pid)], capture_output=True)
            app.wait()
        put_back(parts)
        finish(ok=False, name=name)
        start()
    for folder in (OLD, NEW, WORK / "bad"):
        shutil.rmtree(folder, ignore_errors=True)


if __name__ == "__main__":
    main()
