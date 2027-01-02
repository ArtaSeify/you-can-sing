"""Lining sheets up with recordings, attaching them, and finding lyrics."""

import os
import shutil
import tempfile

os.environ.setdefault("YOUCANSING_DATA", tempfile.mkdtemp(prefix="youcansing-test-"))

import numpy as np
import pytest
from fastapi.testclient import TestClient

from youcansing import follow, library, lyrics, notes, sheet, store
from youcansing.server import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app, base_url="http://127.0.0.1") as c:
        yield c


def perform(entry, folder, key=3, tempo=1.25, intro=6.0):
    """What the app would detect in a recording of a library song: other key, tempo, and an intro."""
    path = folder / f"{entry['id']}.mxl"
    path.write_bytes(library.fetch(entry))
    music = sheet.load(path)
    melody = sheet.one_voice(music["parts"][sheet.pick_melody(music["parts"])]["notes"])
    melody = [n for n in melody if n["end"] < 60]
    sung = [
        {"start": n["start"] * tempo + intro, "end": (n["start"] + (n["end"] - n["start"]) * 0.97) * tempo + intro, "midi": n["midi"] + key + 0.2}
        for n in melody
    ]
    contour = [None] * int((sung[-1]["end"] + 3) / 0.02)
    for n in sung:
        for k in range(int(n["start"] / 0.02), int(n["end"] / 0.02)):
            contour[k] = n["midi"] + 0.3 * np.sin(k * 0.7)
    return path, melody, {
        "version": 2, "duration": len(contour) * 0.02, "notes": sung,
        "contour": {"hop": 0.02, "midi": contour}, "lines": [], "lyrics": {"source": "heard"},
        "phrases": notes.split_phrases(sung), "range": notes.note_range(sung),
    }  # fmt: skip


def entry(words):
    return library.search(words, "popular")[0]


@pytest.fixture(scope="module")
def recorded(client, tmp_path_factory):
    path, melody, analysis = perform(entry("red river valley"), tmp_path_factory.mktemp("sheet"))
    folder = store.song_dir("recorded")
    store.write_json(folder / "analysis.json", analysis)
    store.write_json(folder / "status.json", {"state": "ready"})
    store.update_meta("recorded", id="recorded", title="Red River Valley", artist="", created=1.0, details={})
    yield path, melody, analysis
    shutil.rmtree(folder)


def test_sheet_notes_land_where_they_are_sung(recorded):
    path, melody, analysis = recorded
    music = sheet.load(path)
    found = follow.match(music, sheet.pick_melody(music["parts"]), analysis)
    assert follow.good_enough(found) and found["key"] == 3
    right = sum(
        any(f["id"] == m["id"] and abs(f["start"] - s["start"]) < 0.1 and abs(f["midi"] - s["midi"]) < 0.3 for f in found["notes"])
        for m, s in zip(melody, analysis["notes"])
    )
    assert right >= 0.95 * len(melody)
    gaps = np.diff(found["bars"])
    assert len(gaps) > 5 and np.median(gaps) == pytest.approx(gaps[2], rel=0.1)


def test_attach_and_remove_a_sheet(client, recorded):
    path, _, analysis = recorded
    made = client.post("/api/songs/recorded/sheet", files={"file": ("x.mxl", path.read_bytes())}).json()
    assert made["attached"]["key"] == 3 and made["lyrics"]["source"] == "sheet"
    assert made["analysis"]["bars"] and any(n.get("text") for n in made["analysis"]["notes"])
    drawing = client.get("/api/songs/recorded/sheet?shift=1").text
    assert all(f'"{n["id"]}"' in drawing for n in made["analysis"]["notes"] if n.get("id"))

    wrong = client.post(f"/api/songs/recorded/sheet/{entry('avalon')['id']}")
    assert wrong.status_code == 400 and "match" in wrong.json()["detail"]
    still = client.get("/api/songs/recorded").json()
    assert still["attached"]["key"] == 3 and still["analysis"]["bars"]

    plain = client.delete("/api/songs/recorded/sheet").json()
    assert plain["attached"] is None and plain["analysis"]["notes"] == analysis["notes"]
    assert client.get("/api/songs/recorded/sheet").status_code == 404
    assert client.post("/api/songs/starter-mary/sheet", files={"file": ("x.mxl", b"")}).status_code == 400
    assert "MusicXML" in client.post("/api/songs/recorded/sheet", files={"file": ("x.pdf", b"")}).json()["detail"]


def test_corrected_lyrics_survive_attaching_a_sheet(client, recorded):
    path, _, analysis = recorded
    words = [{"start": 6.0, "end": 7.0, "text": "helo"}]
    store.write_json(
        store.song_dir("recorded") / "analysis.json",
        {**analysis, "lines": [{"start": 6.0, "end": 7.0, "text": "helo", "words": words}]},
    )
    client.patch("/api/songs/recorded", json={"lyrics": ["hello"]})
    made = client.post("/api/songs/recorded/sheet", files={"file": ("x.mxl", path.read_bytes())}).json()
    assert [x["text"] for x in made["analysis"]["lines"]] == ["hello"]
    assert [x["text"] for x in client.delete("/api/songs/recorded/sheet").json()["analysis"]["lines"]] == ["hello"]


def test_search_words_from_file_names():
    assert lyrics.queries("MyGoodSong", "") == ["My Good Song"]
    assert lyrics.queries("Some Song (Official Video) [HD]", "Band") == ["Some Song Band", "Some Song"]


def test_lyrics_must_match_what_was_heard():
    text = "one little duck went swimming far away over the hills and back again today"
    other = "completely unrelated sentence about trains and stations in the winter rain tonight"
    row = {"trackName": "Duck", "artistName": "Pond", "duration": 100, "syncedLyrics": None}
    results = [{**row, "id": 1, "plainLyrics": other}, {**row, "id": 2, "plainLyrics": text}]
    heard = text.replace("little", "brittle").split()
    assert lyrics.find("Duck", "", 100, heard, lambda q: results)["text"] == text
    assert lyrics.find("Duck", "", 100, heard, lambda q: results[:1]) is None

    def offline(q):
        raise OSError

    assert lyrics.find("Duck", "", 100, heard, offline) is None


def test_misheard_song_is_known_by_its_name_and_length():
    words = "one little duck went swimming far away over hills and back again today quite alone".split()
    timed = f"[00:10.00] {' '.join(words[:8])}\n[00:15.00]\n[00:20.00] {' '.join(words[8:])}"
    row = {"id": 1, "trackName": "Duck / Goose", "artistName": "The Pond - Topic", "duration": 101,
           "plainLyrics": " ".join(words), "syncedLyrics": timed}  # fmt: skip
    heard = words[:5] + ["love"] * 10  # a third of it is right

    def find(title="Duck / Goose (feat. Swan)", artist="The Pond", **changes):
        return lyrics.find(title, artist, 100, heard, lambda q: [{**row, **changes}])

    found = find()
    assert lyrics.spans(found["synced"], 100) == ([" ".join(words[:8]), " ".join(words[8:])], [(10, 15), (20, 100)])
    assert find("The Pond - Duck Goose", "")  # the artist may be in a file's name
    assert find(duration=120) is None
    assert find(artistName="Lake") is None
    assert find(trackName="Duck") is None
    assert find(syncedLyrics=None) is None  # there's no telling when its lines are sung


def test_notes_end_when_the_voice_does():
    midi = np.full(200, np.nan)
    midi[20:80] = 60.2
    found = notes.fit_to_contour([{"start": 0.2, "end": 1.9, "midi": 60.0}, {"start": 1.92, "end": 2.0, "midi": 70}], midi, 0.01)
    assert found == [{"start": 0.2, "end": 0.8, "midi": 60.2}]


def test_delays_are_kept_per_headphones(client):
    delays = {"Buds + Mic": {"total": 340, "output": 220}}
    saved = client.put("/api/settings", json={"latency_ms": 340, "delays": delays})
    assert saved.status_code == 200
    settings = store.get("settings")
    assert settings["delays"] == delays and settings["latency_ms"] == 340
    too_long = {"x": {"total": 5000, "output": 0}}
    assert client.put("/api/settings", json={"delays": too_long}).status_code == 422


def test_old_songs_can_be_updated_and_keep_corrected_lyrics(client, recorded, monkeypatch):
    added = []
    monkeypatch.setattr("youcansing.jobs.add", lambda *job: added.append(job))
    folder = store.song_dir("recorded")
    old = {k: v for k, v in store.read_json(folder / "analysis.json").items() if k != "version"}
    store.write_json(folder / "analysis.json", old)
    assert client.get("/api/songs/recorded").json()["outdated"]
    store.update_meta("recorded", lyrics_edited=False)
    later = (folder / "status.json").stat().st_mtime + 60
    os.utime(folder / "analysis.json", (later, later))  # corrected after it was finished
    assert client.post("/api/songs/recorded/redo").status_code == 200
    assert added == [("recorded", "all")] and store.read_meta("recorded")["lyrics_edited"]
    assert client.post("/api/songs/starter-mary/redo").status_code == 400


def test_songs_with_good_notes_only_get_their_words_redone(client, recorded, monkeypatch):
    added = []
    monkeypatch.setattr("youcansing.jobs.add", lambda *job: added.append(job))
    folder = store.song_dir("recorded")
    store.write_json(folder / "analysis.json", {**store.read_json(folder / "analysis.json"), "version": 2})
    store.update_meta("recorded", lyrics_edited=True)
    assert client.post("/api/songs/recorded/redo").status_code == 200
    assert added == [("recorded", "lyrics")] and store.read_meta("recorded")["lyrics_edited"]


def test_sound_profiles_are_shared_by_every_singer(client):
    profiles = [{"id": "ab12", "name": "Speakers", "total": 90, "output": 40}]
    client.put("/api/settings", json={"sound_profiles": profiles, "sound_profile": "ab12"})
    before = client.get("/api/state").json()["current"]
    other = client.post("/api/people", json={"name": "Someone"}).json()
    state = client.get("/api/state").json()
    assert state["current"] != before, other
    assert state["settings"]["sound_profiles"] == profiles and state["settings"]["sound_profile"] == "ab12"
    client.put("/api/settings", json={"sound_profiles": [], "sound_profile": ""})
    assert client.get("/api/state").json()["settings"]["sound_profiles"] == []
    client.delete(f"/api/people/{state['current']}")
    bad = [{**profiles[0], "name": ""}]
    assert client.put("/api/settings", json={"sound_profiles": bad}).status_code == 422
