"""Updating a copy of the app from the address in release.json.

update.json at that address says what the newest version is. It's signed with a
key that never leaves the developer's PC, so a copy only accepts files from there,
whoever controls the address. Songs, scores, settings, and models are not touched.

release.json: number goes up with every version. base goes up when a version needs
newer Python packages than an update can bring, so it takes the full download.
"""

import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import urllib.request
import zipfile

from . import store
from .audio import NO_WINDOW

PARTS = ("singingapp", "web", "library", "phone", "README.md")  # everything an update replaces
WORK = store.ROOT / ".update"
STARTED = WORK / "started.txt"  # written once the window shows, so swap.py knows it worked
RESULT = WORK / "result.json"
MOST_BYTES = 200 * 1024 * 1024
PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")  # "this is a SHA-256", in RSA signatures

close_app = None  # set by __main__ when there is a window to close
_busy = threading.Lock()


class UpdateError(Exception):
    pass


def release():
    return store.read_json(store.ROOT / "singingapp" / "release.json")


def installed_base():
    try:
        return int((store.ROOT / "python" / "base.txt").read_text())
    except (OSError, ValueError):
        return release()["base"]


def signed_by(key, message, signature):
    """RSA with SHA-256 (PKCS #1 v1.5). key: the public modulus in hex."""
    modulus = int(key, 16)
    size = (modulus.bit_length() + 7) // 8
    if len(signature) != size or int.from_bytes(signature, "big") >= modulus:
        return False
    found = pow(int.from_bytes(signature, "big"), 65537, modulus).to_bytes(size, "big")
    ending = b"\0" + PREFIX + hashlib.sha256(message).digest()
    return found == b"\0\1" + b"\xff" * (size - len(ending) - 2) + ending


def fetch(url, limit):
    request = urllib.request.Request(url, headers={"User-Agent": "YouCanSing", "Cache-Control": "no-cache"})
    with urllib.request.urlopen(request, timeout=20) as reply:
        data = reply.read(limit + 1)
    if len(data) > limit:
        raise UpdateError("The update is larger than it should be.")
    return data


def newest():
    """What the newest version is, checked to be from the developer."""
    now = release()
    address = os.environ.get("SINGINGAPP_UPDATES") or now["address"]
    try:
        outer = json.loads(fetch(address.rstrip("/") + "/update.json", 1024 * 1024))
        text = outer["signed"].encode()
        signature = base64.b64decode(outer["signature"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise UpdateError("The update address can't be reached right now.") from error
    if not signed_by(now["key"], text, signature):
        raise UpdateError("The update isn't signed by the app's developer, so it was ignored.")
    return json.loads(text)


def status(look):
    """What to show about updates. look: whether to ask the update address."""
    now = release()
    found = {"number": now["number"], "name": now["name"], "state": "unknown", "next": None}
    result = store.read_json(RESULT)
    if result:  # shown once
        found["result"] = result
        RESULT.unlink(missing_ok=True)
    if not (now["address"] or os.environ.get("SINGINGAPP_UPDATES")):
        return {**found, "state": "off"}
    if not look:
        return found
    try:
        new = newest()
    except UpdateError as error:
        return {**found, "state": "problem", "problem": str(error)}
    if new["number"] <= now["number"]:
        return {**found, "state": "current"}
    state = "available"
    if new["base"] > installed_base():
        state = "full"
    if (store.ROOT / ".git").exists():
        state = "source"
    return {**found, "state": state, "next": {k: new[k] for k in ("number", "name", "notes", "page")} | {"size": new["pc"]["size"]}}


def unpack(data, folder):
    """Unpack an update, refusing anything that doesn't belong in one."""
    import io

    with zipfile.ZipFile(io.BytesIO(data)) as package:
        for entry in package.infolist():
            path = entry.filename.split("/")
            if path[0] not in PARTS or ".." in path or "\\" in entry.filename or ":" in entry.filename:
                raise UpdateError("The update has files it shouldn't, so it was ignored.")
        package.extractall(folder)
    for part in PARTS:
        if not (folder / part).exists():
            raise UpdateError("The update is missing files, so it was ignored.")


def install():
    """Download the newest version, then hand over to swap.py and close the app."""
    if (store.ROOT / ".git").exists():
        raise UpdateError("This is the copy that updates are made from, so it isn't updated this way.")
    if close_app is None:
        raise UpdateError("Open the app in its own window to update it.")
    if not _busy.acquire(blocking=False):
        raise UpdateError("The update is already being installed.")
    try:
        now = release()
        new = newest()
        if new["number"] <= now["number"]:
            raise UpdateError("This is already the newest version.")
        if new["base"] > installed_base():
            raise UpdateError("This version needs the full download.")
        try:
            data = fetch(new["pc"]["url"], MOST_BYTES)
        except OSError as error:
            raise UpdateError("The update couldn't be downloaded. Try again later.") from error
        if hashlib.sha256(data).hexdigest() != new["pc"]["sha256"]:
            raise UpdateError("The update arrived damaged. Try again.")
        shutil.rmtree(WORK, ignore_errors=True)
        try:
            (WORK / "new").mkdir(parents=True)
            unpack(data, WORK / "new")
            # The new files replace this folder's code, so the work is done by a copy kept outside it.
            shutil.copy2(store.ROOT / "singingapp" / "swap.py", WORK / "swap.py")
        except OSError as error:
            raise UpdateError(f"The update couldn't be saved: {error}") from error
        log = open(WORK / "swap.log", "w", encoding="utf-8")
        subprocess.Popen(
            [sys.executable, str(WORK / "swap.py"), str(os.getpid()), str(new["number"]), new["name"], *PARTS],
            cwd=store.ROOT, stdin=subprocess.DEVNULL, stdout=log, stderr=log, creationflags=NO_WINDOW,
        )  # fmt: skip
        threading.Timer(0.5, close_app).start()  # after the page has its answer
    finally:
        _busy.release()


def started():
    """The window is showing this version."""
    if WORK.exists():
        STARTED.write_text(str(release()["number"]))
