import os
import tempfile

os.environ["YOUCANSING_DATA"] = tempfile.mkdtemp(prefix="youcansing-test-")

import numpy as np
import pytest
import soundfile as sf
from fastapi.testclient import TestClient

from youcansing import audio, jobs, starter, store
from youcansing.fit import best_fit
from youcansing.notes import clean_contour, drop_strays, segment_notes, split_phrases
from youcansing.process import split_lines, track_pitch
from youcansing.server import app

HOP = 0.016


def note(midi, start=0.0, length=1.0):
    return {"start": start, "end": start + length, "midi": midi}


@pytest.fixture(scope="module")
def client():
    with TestClient(app, base_url="http://127.0.0.1") as c:
        yield c


def test_vibrato_stays_one_note_and_a_step_becomes_two():
    t = np.arange(0, 1, HOP)
    wobble = 60 + 0.7 * np.sin(2 * np.pi * 5.5 * t)
    found = segment_notes(np.concatenate([wobble, wobble + 2]), HOP)
    assert [round(n["midi"]) for n in found] == [60, 62]


def test_notes_follow_a_recording_that_is_out_of_tune():
    found = segment_notes(np.full(60, 60.4), HOP)
    assert found[0]["midi"] == pytest.approx(60.4, abs=0.02)


def test_contour_fixes_octave_blip_and_drops_specks():
    midi = np.full(100, 60.0)
    midi[50:53] = 72
    assert np.nanmax(clean_contour(midi, HOP)) == 60
    speck = np.full(100, np.nan)
    speck[50:52] = 60
    assert np.isnan(clean_contour(speck, HOP)).all()


def test_pitch_tracker_hears_the_starter_melody():
    song = starter.SONGS[0]
    notes, *_ = starter.score(song)
    track = np.zeros(int(16000 * (notes[-1]["end"] + 1)), dtype=np.float32)
    for n in notes:
        t = np.arange(int(16000 * (n["end"] - n["start"]))) / 16000
        f = 440 * 2 ** ((n["midi"] - 69) / 12)
        a = int(n["start"] * 16000)
        track[a : a + len(t)] = sum(np.sin(2 * np.pi * f * k * t) / k for k in (1, 2, 3)) * 0.2
    midi, hop = track_pitch(track)
    for n in notes:
        heard = np.nanmedian(midi[int(n["start"] / hop) + 3 : int(n["end"] / hop) - 3])
        assert heard == pytest.approx(n["midi"], abs=0.15)


def test_fit_is_honest_about_the_original_key():
    easy = best_fit([note(60), note(64)], 52, 72)
    assert (easy["verdict"], easy["shift"], easy["octave"]) == ("great", 0, 0)
    high = best_fit([note(60), note(60), note(71), note(70)], 52, 69)  # too low an octave down
    assert high["verdict"] == "hard" and high["problem"] == "high"
    assert high["shift"] < 0 and high["better"] == "great"
    low = best_fit([note(50), note(47), note(64)], 52, 69)
    assert low["problem"] == "low" and low["shift"] > 0
    deep = best_fit([note(69), note(72)], 45, 66)
    assert (deep["octave"], deep["shift"], deep["verdict"]) == (-1, 0, "great")
    wide = best_fit([note(48), note(84)], 55, 65)
    assert (wide["verdict"], wide["problem"], wide["better"]) == ("hard", "wide", "hard")
    assert best_fit([note(60)], None, None) is None


def test_a_song_at_the_very_top_of_the_voice_is_not_comfortable():
    # Reachable, but nobody enjoys a whole song on their highest notes.
    assert best_fit([note(69), note(70), note(58)], 50, 70)["verdict"] != "great"
    # One brief high note is fine.
    assert best_fit([note(60, 0, 30), note(69, 31, 1)], 50, 70)["verdict"] == "great"


def test_stray_notes_go_but_real_leaps_stay():
    melody = [note(60, 0), note(74, 1.05, 0.12), note(60, 1.25), note(72, 2.3), note(60, 3.4)]
    assert [n["midi"] for n in drop_strays(melody)] == [60, 60, 72, 60]


def test_squashed_lyrics_are_dropped():
    assert split_lines([{"start": 1, "end": 1.02, "text": "la"}] * 5) == []


def test_phrases_and_lines():
    assert len(split_phrases([note(60, 0), note(60, 1.1), note(60, 5)])) == 2
    words = [{"start": i, "end": i + 0.9, "text": "la"} for i in range(20)]
    assert [len(x["words"]) for x in split_lines(words)] == [9, 11]


@pytest.mark.parametrize("song", starter.SONGS, ids=lambda s: s["id"])
def test_starter_chords_cover_the_melody_exactly(song):
    notes, lines, chords, length = starter.score(song)
    assert chords[-1][1] + chords[-1][2] == pytest.approx(length - 1.5, abs=0.01)
    assert all(a["end"] <= b["start"] for a, b in zip(notes, notes[1:]))


def test_shifted_audio_has_the_right_pitch_and_length(client):
    folder = store.song_dir("starter-mary")
    path = audio.rendered(folder, "vocals", 3, 0.75)
    samples, _ = sf.read(path, always_2d=True)
    original, _ = sf.read(folder / "vocals.flac", always_2d=True)
    assert len(samples) == pytest.approx(len(original) / 0.75, rel=0.005)
    from youcansing.process import to_mono_16k

    midi, hop = track_pitch(to_mono_16k(samples.T))
    first = store.read_json(folder / "analysis.json")["notes"][0]
    middle = (first["start"] + first["end"]) / 2 / 0.75
    assert midi[int(middle / hop)] == pytest.approx(first["midi"] + 3, abs=0.2)


def test_joined_pieces_have_no_gaps_or_clicks():
    t = np.arange(50 * audio.RATE) / audio.RATE
    tone = 0.3 * np.sin(2 * np.pi * 220 * t).astype(np.float32)
    out = audio.change(np.stack([tone, tone]), 2, 0.9, keep_voice=False)[0]
    assert len(out) == pytest.approx(len(tone) / 0.9, abs=2)
    middle = out[audio.RATE : -audio.RATE]
    peaks = np.abs(middle[: len(middle) // 441 * 441]).reshape(-1, 441).max(1)
    assert peaks.min() > 0.25 and peaks.max() < 0.35
    assert np.abs(np.diff(middle)).max() < 0.3 * 2 * np.pi * 247 / audio.RATE * 1.3


def test_api_basics(client):
    listed = client.get("/api/songs").json()
    assert len(listed) == len(starter.SONGS) and listed[0]["fit"] is None
    assert client.put("/api/profile", json={"low": 48, "high": 67}).status_code == 200
    assert client.get("/api/songs").json()[0]["fit"]["verdict"]
    assert client.put("/api/profile", json={"low": 60, "high": 60}).status_code == 400
    assert client.delete("/api/songs/starter-mary").status_code == 400
    assert client.get("/api/songs/..%5C..%5Cx").status_code == 404
    assert client.get("/api/songs/nope").status_code == 404
    bad = client.get("/api/songs/starter-mary/audio/vocals?shift=40")
    assert bad.status_code == 400


def test_other_websites_are_refused(client):
    assert client.get("/api/state", headers={"origin": "http://evil.test"}).status_code == 403
    assert client.get("/api/state", headers={"host": "evil.test"}).status_code == 403


def test_upload_edit_and_delete(client, monkeypatch):
    monkeypatch.setattr(jobs, "add", lambda song_id: None)
    assert client.post("/api/songs", files={"file": ("x.exe", b"no")}).status_code == 400
    made = client.post("/api/songs", files={"file": ("Someone - A Song.mp3", b"junk")}).json()
    assert (made["title"], made["artist"]) == ("A Song", "Someone")
    url = f"/api/songs/{made['id']}"
    line = {"start": 0, "end": 2, "text": "a b", "words": [
        {"start": 0, "end": 1, "text": "a"}, {"start": 1, "end": 2, "text": "b"}]}  # fmt: skip
    folder = store.song_dir(made["id"])
    store.write_json(folder / "analysis.json", {
        "duration": 2, "notes": [note(60)], "range": {"low": 60, "high": 60}, "lines": [line, line]})
    store.write_json(folder / "status.json", {"state": "ready"})
    edited = client.patch(url, json={"title": "B", "lyrics": ["one two three", ""]}).json()
    assert edited["title"] == "B"
    assert [w["text"] for w in edited["analysis"]["lines"][0]["words"]] == ["one", "two", "three"]
    assert len(edited["analysis"]["lines"]) == 1
    assert client.delete(url).status_code == 200
    assert not folder.exists()


def test_the_main_output_is_kept_for_every_singer(client):
    assert client.get("/api/state").json()["settings"]["output_id"] == ""
    client.put("/api/settings", json={"output_id": "abc"})
    client.post("/api/people", json={"name": "Second"})
    assert client.get("/api/state").json()["settings"]["output_id"] == "abc"
    client.put("/api/settings", json={"output_id": ""})
    assert client.get("/api/state").json()["settings"]["output_id"] == ""
    assert client.put("/api/settings", json={"output_id": "x" * 201}).status_code == 422


def test_extra_outputs_are_kept(client):
    saved = client.put("/api/settings", json={"extra_outputs": ["abc"], "output_offsets": {"A + B": -120}}).json()
    assert saved["extra_outputs"] == ["abc"] and saved["output_offsets"] == {"A + B": -120}
    assert client.put("/api/settings", json={"extra_outputs": []}).json()["extra_outputs"] == []


def test_new_songs_are_grouped_by_difficulty():
    assert sum(s["level"] < 4 for s in starter.TUNES) >= 14 and sum(s["level"] >= 4 for s in starter.TUNES) >= 10
    assert len({s["id"] for s in starter.SONGS}) == len(starter.SONGS)


def test_scales_go_where_their_names_say():
    steps = {"do": 0, "re": 2, "mi": 4, "fa": 5, "sol": 7, "la": 9, "ti": 11}
    steps |= {"di": 1, "ri": 3, "fi": 6, "si": 8, "li": 10, "ra": 1, "me": 3, "se": 6, "le": 8, "te": 10}
    for song in starter.SCALES:
        notes, lines, *_ = starter.score(song)
        words = [w["text"] for x in lines for w in x["words"]]
        assert len(words) == len(notes)
        do = None
        for note, word in zip(notes, words):
            if word == "do" and (do is None or song["id"] == "scale-climb"):
                do = note["midi"]
            assert (note["midi"] - do) % 12 == steps[word], (song["id"], word)


def test_chords_can_be_minor_flat_moved_or_open():
    assert starter.chord_notes("Am") == (57, 60, 64)
    assert starter.chord_notes("Bb") == (58, 62, 65)
    assert starter.chord_notes("C", -5) == (55, 59, 62)
    assert starter.chord_notes("C5") == (48, 60, 55)
