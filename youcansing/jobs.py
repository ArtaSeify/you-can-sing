"""One-at-a-time queue of songs being prepared."""

import queue
import subprocess
import sys
import threading

from . import store
from .audio import NO_WINDOW

_queue: queue.Queue = queue.Queue()
_lock = threading.Lock()
_current = {"id": None, "process": None}


def add(song_id, job="all"):
    """job: "all" prepares the whole song, "lyrics" only redoes the words,
    "fill" only adds notes for words that have none."""
    store.write_json(store.song_dir(song_id) / "status.json", {"state": "queued", "job": job})
    _queue.put(song_id)


def cancel(song_id):
    """Stop a song that is being prepared. The caller deletes its folder."""
    with _lock:
        if _current["id"] == song_id and _current["process"]:
            _current["process"].kill()
            _current["process"].wait()


def _work():
    while True:
        song_id = _queue.get()
        folder = store.song_dir(song_id)
        with _lock:
            if not (folder / "meta.json").exists():
                continue  # deleted while waiting
            job = (store.read_json(folder / "status.json") or {}).get("job", "all")
            log = open(folder / "process.log", "w", encoding="utf-8")
            process = subprocess.Popen(
                [sys.executable, "-m", "youcansing.process", song_id, job],
                cwd=store.ROOT, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                creationflags=NO_WINDOW,
            )  # fmt: skip
            _current.update(id=song_id, process=process)
        code = process.wait()
        log.close()
        with _lock:
            _current.update(id=None, process=None)
        state = (store.read_json(folder / "status.json") or {}).get("state")
        if (folder / "analysis.json").exists() and code != 0:
            # It could be sung before, so it still can.
            store.write_json(
                folder / "status.json",
                {"state": "ready", "warning": "Updating this song didn't work, so it's unchanged."},
            )
        elif folder.exists() and code != 0 and state != "error":
            store.write_json(
                folder / "status.json",
                {"state": "error", "error": "Preparing this song stopped unexpectedly."},
            )


def stop():
    with _lock:
        if _current["process"]:
            _current["process"].kill()


def start():
    for folder in sorted(store.SONGS.glob("*")):
        status = store.read_json(folder / "status.json") or {}
        if status.get("state") in ("queued", "processing"):
            add(folder.name, status.get("job", "all"))
    threading.Thread(target=_work, daemon=True).start()
