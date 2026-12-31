import json
import os
import tempfile
from concurrent.futures import ThreadPoolExecutor

os.environ.setdefault("YOUCANSING_DATA", tempfile.mkdtemp(prefix="youcansing-test-"))

import mido
import numpy as np
import pytest
import soundfile as sf
from fastapi.testclient import TestClient

from youcansing import details, library, sheet, store
from youcansing.server import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app, base_url="http://127.0.0.1") as c:
        yield c


def measure(*body, before="", after=""):
    return f"<measure>{before}{''.join(body)}{after}</measure>"


def n(step, beats=1, *lyrics, extra="", octave=4):
    words = "".join(f'<lyric number="{i}"><text>{t}</text></lyric>' for i, t in enumerate(lyrics, 1))
    return (
        f"<note><pitch><step>{step}</step><octave>{octave}</octave></pitch>"
        f"<duration>{beats}</duration>{extra}{words}</note>"
    )


START = "<attributes><divisions>1</divisions><time><beats>4</beats><beat-type>4</beat-type></time></attributes>"
TEMPO = '<direction><sound tempo="120"/></direction>'
AGAIN = '<barline><repeat direction="backward"/></barline>'


def ending(number, kind="start"):
    return f'<barline><ending number="{number}" type="{kind}"/></barline>'


def score(tmp_path, *measures, more=""):
    path = tmp_path / "s.musicxml"
    path.write_text(
        "<score-partwise><work><work-title>T</work-title></work><part-list>"
        '<score-part id="P1"><part-name>Voice</part-name></score-part>'
        '<score-part id="P2"><part-name>Piano</part-name></score-part></part-list>'
        f'<part id="P1">{"".join(measures)}</part>{more}</score-partwise>',
        encoding="utf-8",
    )
    return path


def test_repeat_with_two_endings_and_second_verse(tmp_path):
    path = score(
        tmp_path,
        measure(START, TEMPO, n("C", 4, "one", "two")),
        measure(n("D", 4, "first"), before=ending(1), after=ending(1, "stop") + AGAIN),
        measure(n("E", 4, "last"), before=ending(2), after=ending(2, "stop")),
        measure(n("F", 4, "end")),
    )
    notes = sheet.load(path)["parts"][0]["notes"]
    assert [(x["midi"], x["text"], x["start"]) for x in notes] == [
        (60, "one", 0), (62, "first", 2), (60, "two", 4), (64, "last", 6), (65, "end", 8),
    ]  # fmt: skip


def test_da_capo_al_fine():
    def m(*marks, **more):
        return {"forward": False, "backward": 0, "ending": None, "marks": set(marks), **more}

    assert sheet.unfold([m(), m("fine"), m("dacapo")]) == [0, 1, 2, 0, 1]
    assert sheet.unfold([m(), m("segno"), m("tocoda"), m("dalsegno"), m("coda")]) == [0, 1, 2, 3, 1, 2, 4]
    assert sheet.unfold([m(backward=2), m(backward=3)]) == [0, 0, 1, 1, 1]


def test_verses_written_under_unrepeated_music_are_all_sung(tmp_path):
    path = score(tmp_path, measure(START, n("C", 4, "a", "b", "c")))
    assert [x["text"] for x in sheet.load(path)["parts"][0]["notes"]] == ["a", "b", "c"]


def test_verse_numbers_and_written_hyphens_are_cleaned(tmp_path):
    path = score(tmp_path, measure(START, n("C", 2, "1.\xa0Im"), n("D", 2, "Be-\xa0fore")))
    assert [x["text"] for x in sheet.load(path)["parts"][0]["notes"]] == ["Im", "Before"]
    path = score(tmp_path, measure(START, n("C", 2, "Be-"), n("D", 2, "fore")))
    assert [w["text"] for w in sheet.words_of(sheet.load(path)["parts"][0]["notes"])] == ["Before"]


def test_ties_chords_and_part_choice(tmp_path):
    piano = f'<part id="P2">{measure(START, n("C", 4, octave=6))}{measure(n("C", 4, octave=6))}</part>'
    path = score(
        tmp_path,
        measure(START, n("G", 4, "la", extra='<tie type="start"/>')),
        measure(n("G", 2, extra='<tie type="stop"/>'), n("A", 2, "la")),
        more=piano,
    )
    music = sheet.load(path, bpm=60)
    voice = music["parts"][0]["notes"]
    assert [(x["start"], x["end"]) for x in voice] == [(0, 6), (6, 8)]
    several = [{"start": 0, "end": 1, "midi": m, "text": None} for m in (60, 67, 64)]
    assert [x["midi"] for x in sheet.one_voice(several)] == [67]


@pytest.mark.parametrize("text", ["nonsense", "<html/>", "<score-partwise/>", "PK\x03\x04junk"])
def test_bad_sheets_give_a_readable_error(client, text):
    reply = client.post("/api/songs", files={"file": ("x.mxl", text.encode())})
    assert reply.status_code == 400 and "music" in reply.json()["detail"].lower()


def test_pictures_get_advice(client):
    assert "MusicXML" in client.post("/api/songs", files={"file": ("x.pdf", b"%PDF")}).json()["detail"]


def test_midi_with_karaoke_words(client, tmp_path):
    midi = mido.MidiFile(ticks_per_beat=480)
    tune, bass = mido.MidiTrack(), mido.MidiTrack()
    tune.append(mido.MetaMessage("set_tempo", tempo=600000))
    words = ["Hel", "lo ", "you ", "sing", "ing ", "in ", "the ", "sun", "shine"]
    for i, word in enumerate(words):
        tune.append(mido.MetaMessage("lyrics", text=word, time=0))
        tune.append(mido.Message("note_on", note=60 + i, velocity=80, time=0))
        tune.append(mido.Message("note_off", note=60 + i, time=480))
    bass.append(mido.Message("note_on", note=36, velocity=80, channel=1))
    bass.append(mido.Message("note_off", note=36, channel=1, time=4000))
    midi.tracks += [bass, tune]
    midi.save(tmp_path / "k.mid")
    made = client.post("/api/songs", files={"file": ("Some One - Tune.mid", (tmp_path / "k.mid").read_bytes())}).json()
    assert (made["title"], made["artist"], made["sheet"]["part"]) == ("Tune", "Some One", 1)
    analysis = client.get(f"/api/songs/{made['id']}").json()["analysis"]
    assert " ".join(x["text"] for x in analysis["lines"]) == "Hello you singing in the sunshine"
    steps = np.diff([x["start"] for x in analysis["notes"]])
    assert steps == pytest.approx(0.6, abs=0.01)
    changed = client.patch(f"/api/songs/{made['id']}", json={"part": 0, "bpm": 50}).json()
    assert changed["sheet"]["part"] == 0 and len(changed["analysis"]["notes"]) == 1
    assert client.get(f"/api/songs/{made['id']}/sheet").status_code == 404


def test_library_song_is_added_drawn_and_transposed(client):
    client.put("/api/profile", json={"low": 45, "high": 64})
    found = client.get("/api/library?q=red river valley").json()["songs"][0]
    assert found["fit"] and not found["added"]
    made = client.post(f"/api/library/{found['id']}").json()
    assert made["status"]["state"] == "ready"
    picture = client.get(f"/api/songs/{made['id']}/sheet?shift=2").text
    notes = client.get(f"/api/songs/{made['id']}").json()["analysis"]["notes"]
    assert all(f'"{x["id"]}"' in picture for x in notes)
    assert client.get("/api/library?q=red river valley").json()["songs"][0]["added"]


def test_sheets_can_be_drawn_from_any_thread(tmp_path):
    path = score(tmp_path, measure(START, n("C", 4, "la")))
    sheet.draw(path, 0)
    with ThreadPoolExecutor(3) as pool:
        assert all("<svg" in s for s in pool.map(lambda shift: sheet.draw(path, shift), range(3)))


def test_library_leaves_out_newer_songs():
    titles = {s["title"] for s in library.catalogue()["songs"]}
    assert not titles & {"Blue Moon", "Dearly Beloved", "Tangerine", "I Married an Angel"}
    assert all(s.get("year", 0) <= 1930 for s in library.catalogue()["songs"])


def test_each_singer_has_their_own_things_and_songs_are_shared(client):
    client.put("/api/profile", json={"low": 45, "high": 64})
    client.put("/api/settings", json={"difficulty": "strict", "latency_ms": 95})
    songs = len(client.get("/api/songs").json())
    first = client.get("/api/state").json()["current"]
    new = client.post("/api/people", json={"name": " Sam "}).json()
    assert new["profile"]["low"] is None and new["history"] == []
    assert new["settings"]["difficulty"] == "easy" and new["settings"]["latency_ms"] == 95
    assert len(client.get("/api/songs").json()) == songs
    client.post("/api/history", json={"song_id": "starter-mary", "score": 50, "shift": 0, "speed": 1, "difficulty": "easy"})
    assert client.post("/api/people", json={"name": "sam"}).status_code == 400
    back = client.post(f"/api/people/{first}/select").json()
    assert back["profile"]["low"] == 45 and back["history"] == []
    left = client.delete(f"/api/people/{new['current']}").json()
    assert [p["id"] for p in left["people"]] == [first]
    assert client.delete(f"/api/people/{first}").status_code == 400


def test_singing_together_saves_each_score_to_its_singer(client):
    first = client.get("/api/state").json()["current"]
    second = client.post("/api/people", json={"name": "Sam"}).json()["current"]
    result = {"song_id": "starter-mary", "shift": 0, "speed": 1, "difficulty": "easy"}
    client.post("/api/history", json={**result, "score": 70, "person": first})
    client.post("/api/history", json={**result, "score": 40, "person": second})
    assert client.post("/api/history", json={**result, "score": 1, "person": "nobody"}).status_code == 404
    group = [{"id": first, "mic": ""}, {"id": second, "mic": "abc"}]
    client.put("/api/settings", json={"group": group})
    state = client.get("/api/state").json()
    assert [r["score"] for r in state["history"]] == [40] and "person" not in state["history"][0]
    state = client.post(f"/api/people/{first}/select").json()
    assert [r["score"] for r in state["history"]] == [70]
    assert state["settings"]["group"] == group  # the group belongs to the computer
    client.delete(f"/api/people/{second}")


def test_old_saves_move_to_the_first_profile(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DATA", tmp_path)
    (tmp_path / "profile.json").write_text('{"low": 40, "high": 60, "tested_at": 1}')
    (tmp_path / "history.json").write_text('[{"score": 5}]')
    (tmp_path / "settings.json").write_text('{"latency_ms": 120, "difficulty": "normal"}')
    store.set_up_people()
    store.set_up_people()
    assert store.get("profile")["low"] == 40 and store.get("history") == [{"score": 5}]
    assert store.get("settings")["latency_ms"] == 120 and store.get("settings")["difficulty"] == "normal"
    assert json.loads((tmp_path / "before-profiles" / "history.json").read_text()) == [{"score": 5}]


PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20


def test_details_from_each_kind_of_file(tmp_path):
    from mutagen.flac import FLAC, Picture
    from mutagen.id3 import APIC, COMM, ID3, TALB, TCON, TDRC, TIT2, TRCK, USLT

    sf.write(tmp_path / "a.flac", np.zeros(44100), 44100)
    flac = FLAC(tmp_path / "a.flac")
    flac.update({"title": "Song", "album": "Record", "date": "1977-05-01", "composer": ["A", "B"]})
    art = Picture()
    art.data, art.mime = PNG, "image/png"
    flac.add_picture(art)
    flac.save()
    found, cover = details.read(tmp_path / "a.flac")
    assert found["album"] == "Record" and found["year"] == "1977" and found["composer"] == "A, B"
    assert cover == PNG and found["format"].startswith("FLAC")

    sf.write(tmp_path / "b.mp3", np.zeros(44100), 44100, format="MP3")
    tags = ID3()
    for tag in (
        TIT2(3, "Song"), TALB(3, "Record"), TDRC(3, "1980"), TCON(3, "(17)"), TRCK(3, "3/12"),
        COMM(3, "eng", "", "hello"), USLT(3, "eng", "", "la la\nla"), APIC(3, "image/png", 3, "", PNG),
    ):  # fmt: skip
        tags.add(tag)
    tags.save(tmp_path / "b.mp3")
    found, cover = details.read(tmp_path / "b.mp3")
    assert (found["track"], found["comment"], found["lyrics"]) == ("3/12", "hello", "la la\nla")
    assert found["genre"] == "Rock" and cover == PNG
    (tmp_path / "c.mp3").write_bytes(b"broken")
    assert details.read(tmp_path / "c.mp3") == ({}, None)


def test_lyrics_in_the_file_replace_misheard_ones():
    heard = "hello darkness my old fried I've come to talk with you a gain".split()
    lines = [{"words": [{"start": i, "end": i + 0.8, "text": w} for i, w in enumerate(heard)]}]
    text = "[Verse 1]\n[00:01.00]Hello darkness, my old friend\nI've come to talk with you again"
    fixed = details.align(text, lines)
    assert [x["text"] for x in fixed] == ["Hello darkness, my old friend", "I've come to talk with you again"]
    assert fixed[1]["start"] == 5 and all(w["end"] >= w["start"] for x in fixed for w in x["words"])
    assert details.align("completely different words about nothing here at all", lines) is None
