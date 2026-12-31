"""The built-in catalogue of free sheet music. See library/README.md for sources."""

import re
import unicodedata
import urllib.request
import zipfile
from functools import lru_cache

from . import store

FOLDER = store.ROOT / "library"
MAX_BYTES = 20 * 1024 * 1024


@lru_cache(maxsize=1)
def catalogue():
    return store.read_json(FOLDER / "index.json", {"classical_base": "", "songs": []})


def _plain(text):
    text = unicodedata.normalize("NFKD", text.lower())
    return re.sub(r"[^\w ]", "", "".join(c for c in text if not unicodedata.combining(c)))


@lru_cache(maxsize=1)
def _searchable():
    return [(s, _plain(f"{s['title']} {s['artist']} {s.get('year', '')}")) for s in catalogue()["songs"]]


def search(query, kind):
    words = _plain(query).split()
    return [s for s, text in _searchable() if s["kind"] == kind and all(w in text for w in words)]


def find(entry_id):
    return next((s for s in catalogue()["songs"] if s["id"] == entry_id), None)


def notes_of(entry):
    """Stand-in notes from the time spent on each pitch: enough to judge the fit."""
    return [{"start": 0, "end": t, "midi": int(m)} for m, t in entry.get("pitches", {}).items()]


def fetch(entry) -> bytes:
    if entry["kind"] == "popular":
        with zipfile.ZipFile(FOLDER / "songs.zip") as archive:
            return archive.read(entry["file"])
    url = catalogue()["classical_base"] + entry["file"]
    with urllib.request.urlopen(url, timeout=20) as response:
        data = response.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise OSError("too big")
    return data
