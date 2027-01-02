"""Paths and small JSON files. Everything the app knows lives under data/."""

import json
import os
import re
import threading
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
DATA = Path(os.environ.get("YOUCANSING_DATA", ROOT / "data"))
SONGS = DATA / "songs"
MODELS = Path(os.environ.get("YOUCANSING_MODELS", ROOT / "models"))

ID_PATTERN = re.compile(r"^[a-z0-9-]{1,64}$")

# Each person has their own copy of these, except that the microphone and its
# delay belong to the computer.
DEVICE = ("mic_id", "output_id", "latency_ms", "delays", "sound_profiles", "sound_profile", "extra_outputs", "output_offsets", "find_lyrics", "group", "check_updates")
DEFAULTS = {
    "profile": {"low": None, "high": None, "tested_at": None},
    "settings": {
        "mic_id": "",
        "output_id": "",  # the main output; empty means whatever Windows uses
        "latency_ms": 60,
        # Measured for each pair of headphones: {name: {"total": ms, "output": ms}}
        "delays": {},
        # Named delays to switch between: [{"id", "name", "total": ms, "output": ms}], and the one in use
        "sound_profiles": [],
        "sound_profile": "",
        # Outputs to play through besides the main one, and how much earlier each plays: {names: ms}
        "extra_outputs": [],
        "output_offsets": {},
        "find_lyrics": True,
        "check_updates": True,
        "group": [],  # who sang together last: [{"id": person, "mic": microphone}]
        "difficulty": "easy",
        "karaoke": False,
        "hide_singing": False,
        "hide_notes": False,
        "vocals_volume": 0.6,
        "backing_volume": 0.9,
    },
    "lessons": {},
    "history": [],
}

# Reentrant: update() holds it across a read and a write.
_lock = threading.RLock()


def read_json(path: Path, default=None):
    # os.replace on Windows can briefly make the file unreadable to others.
    for attempt in range(20):
        try:
            return json.loads(path.read_text("utf-8"))
        except FileNotFoundError:
            return default
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.02)


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False), "utf-8")
    for attempt in range(20):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 19:
                tmp.unlink(missing_ok=True)
                raise
            time.sleep(0.02)


def people():
    return read_json(DATA / "people.json")


def change_people(change):
    with _lock:
        value = change(people())
        write_json(DATA / "people.json", value)
        return value


def person_dir(person_id: str) -> Path:
    if not ID_PATTERN.fullmatch(person_id):
        raise ValueError("bad person id")
    return DATA / "people" / person_id


def set_up_people() -> None:
    """Make the first person, giving them anything saved before there were profiles."""
    if people():
        return
    folder = person_dir("me")
    old = [DATA / f"{name}.json" for name in DEFAULTS if (DATA / f"{name}.json").exists()]
    for path in old:
        value = read_json(path)
        if path.stem == "settings":
            write_json(DATA / "device.json", {k: value[k] for k in DEVICE if k in value})
        write_json(folder / path.name, value)
    write_json(DATA / "people.json", {"current": "me", "people": [{"id": "me", "name": "Me"}]})
    for path in old:  # kept as a backup
        (DATA / "before-profiles").mkdir(exist_ok=True)
        path.replace(DATA / "before-profiles" / path.name)


def get(name: str, person: str | None = None):
    """Something saved for a person; by default, for whoever is singing now."""
    folder = person_dir(person or people()["current"])
    default = json.loads(json.dumps(DEFAULTS[name]))
    value = read_json(folder / f"{name}.json", None)
    if isinstance(default, dict):
        value = {**default, **(value or {})}
        if name == "settings":
            value.update({k: default[k] for k in DEVICE})
            value.update(read_json(DATA / "device.json", {}))
        return value
    return default if value is None else value


def update(name: str, change, person: str | None = None):
    """Apply change(value) -> value for a person (the current one by default) and save the result."""
    with _lock:
        person = person or people()["current"]
        value = change(get(name, person))
        if name == "settings":
            write_json(DATA / "device.json", {k: value[k] for k in DEVICE})
        write_json(person_dir(person) / f"{name}.json", value)
        return value


def lyrics_lookup() -> bool:
    return read_json(DATA / "device.json", {}).get("find_lyrics", True)


def song_dir(song_id: str) -> Path:
    if not ID_PATTERN.fullmatch(song_id):
        raise ValueError("bad song id")
    return SONGS / song_id


def read_meta(song_id: str):
    return read_json(song_dir(song_id) / "meta.json")


def update_meta(song_id: str, **changes):
    """Song titles and so on. Only the server process writes this file."""
    with _lock:
        path = song_dir(song_id) / "meta.json"
        meta = {**(read_json(path) or {}), **changes}
        write_json(path, meta)
        return meta
