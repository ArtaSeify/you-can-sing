"""Attacks: other websites, harmful files, and requests made to break something."""

import os
import subprocess
import tempfile

os.environ.setdefault("YOUCANSING_DATA", tempfile.mkdtemp(prefix="youcansing-test-"))

import mido
import pytest
from fastapi.testclient import TestClient

from youcansing import audio, sheet
from youcansing.server import app

NOTE = "<note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration><voice>{}</voice></note>"


@pytest.fixture(scope="module")
def client():
    with TestClient(app, base_url="http://127.0.0.1") as c:
        yield c


def score(body, head=""):
    return (
        f'<?xml version="1.0"?>{head}<score-partwise><part-list><score-part id="P1"><part-name>Voice</part-name>'
        f'</score-part></part-list><part id="P1"><measure number="1"><attributes><divisions>1</divisions></attributes>'
        f"{body}</measure></part></score-partwise>"
    )


def test_other_websites_cannot_use_the_app(client):
    for headers in (
        {"host": "evil.example"}, {"host": "testserver"}, {"origin": "http://evil.example"}, {"origin": "null"},
        {"origin": "http://127.0.0.1:3000"}, {"sec-fetch-site": "cross-site"}, {"sec-fetch-site": "same-site"},
    ):  # fmt: skip
        assert client.get("/api/state", headers=headers).status_code == 403, headers
        assert client.post("/api/people", json={"name": "Eve"}, headers=headers).status_code == 403, headers
    assert client.get("/api/state", headers={"sec-fetch-site": "same-origin"}).status_code == 200
    assert client.get("/", headers={"sec-fetch-site": "none"}).status_code == 200


def test_pages_can_only_run_our_own_code(client):
    for path in ("/", "/js/app.js", "/api/state"):
        headers = client.get(path).headers
        assert "default-src 'self'" in headers["content-security-policy"]
        assert "font-src 'self' data:" in headers["content-security-policy"]  # sheet music brings its own font
        assert "script-src" not in headers["content-security-policy"]  # so inline scripts stay off too
        assert headers["x-content-type-options"] == "nosniff" and headers["x-frame-options"] == "DENY"
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404


def test_a_sheet_with_scripts_in_it_cannot_run_them(client):
    evil = NOTE.format(1) + "<direction><direction-type><words>&lt;script&gt;alert(1)&lt;/script&gt;</words></direction-type></direction>"
    added = client.post("/api/songs", files={"file": ("x.musicxml", score(evil + NOTE.format(1)))})
    assert added.status_code == 200
    reply = client.get(f"/api/songs/{added.json()['id']}/sheet")
    assert reply.status_code == 200 and "<script" not in reply.text
    assert "sandbox" in reply.headers["content-security-policy"] and "default-src 'none'" in reply.headers["content-security-policy"]
    client.delete(f"/api/songs/{added.json()['id']}")


@pytest.mark.parametrize("body", [
    NOTE.format(1) + "<forward><duration>3e6</duration></forward>",
    NOTE.format(1) + "<forward><duration>1e300</duration></forward>",
    "".join(NOTE.format(i) for i in range(sheet.MAX_VOICES + 1)),
    NOTE.format(1) * (sheet.MAX_NOTES + 1),
])  # fmt: skip
def test_small_files_that_claim_to_be_endless_are_refused(tmp_path, body):
    path = tmp_path / "x.musicxml"
    path.write_text(score(body))
    with pytest.raises(sheet.SheetError):
        sheet.load(path)


def test_sheets_that_unfold_or_read_other_files_are_refused(tmp_path):
    (tmp_path / "secret.txt").write_text("secret")
    unfold = "".join(f'<!ENTITY {b} "{f"&{a};" * 10}">' for a, b in zip("abcdefgh", "bcdefghi"))
    for head, word in (
        (f'<!DOCTYPE x [<!ENTITY a "aaaaaaaaaa">{unfold}]>', "&i;"),
        (f'<!DOCTYPE x [<!ENTITY s SYSTEM "{(tmp_path / "secret.txt").as_uri()}">]>', "&s;"),
    ):
        path = tmp_path / "x.musicxml"
        path.write_text(score(f"<direction><words>{word}</words></direction>" + NOTE.format(1), head))
        with pytest.raises(sheet.SheetError):
            sheet.load(path)


def test_an_endless_midi_file_is_refused(tmp_path):
    midi = mido.MidiFile(ticks_per_beat=1)
    midi.tracks.append(mido.MidiTrack([
        mido.Message("note_on", note=60, velocity=9, time=0), mido.Message("note_off", note=60, time=2_000_000),
    ]))  # fmt: skip
    midi.save(tmp_path / "x.mid")
    with pytest.raises(sheet.SheetError):
        sheet.load(tmp_path / "x.mid")


def test_a_playlist_dressed_up_as_a_song_cannot_open_other_files(tmp_path):
    import imageio_ffmpeg

    private = tmp_path / "private.mp3"
    make = [imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-f", "lavfi", "-i", "sine=d=3"]
    subprocess.run([*make, str(private)], check=True)
    assert audio.decode(private).shape[1] > audio.RATE
    song = tmp_path / "song.mp3"
    for text in (
        "ffconcat version 1.0\nfile private.mp3\n",
        "#EXTM3U\n#EXT-X-TARGETDURATION:3\n#EXTINF:3,\nprivate.mp3\n#EXT-X-ENDLIST\n",
    ):
        song.write_text(text)
        with pytest.raises(ValueError):
            audio.decode(song)


@pytest.mark.parametrize("name", ["wav", "flac", "ogg", "opus", "m4a", "aac", "wma", "aiff", "mp4", "mkv", "mov", "webm"])
def test_every_kind_of_song_still_opens(tmp_path, name):
    import imageio_ffmpeg

    path = tmp_path / f"song.{name}"
    codec = ["-c:a", "libopus"] if name in ("webm", "opus") else []
    subprocess.run(
        [imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-f", "lavfi", "-i", "sine=d=2", *codec, str(path)], check=True
    )
    assert audio.decode(path).shape[1] > audio.RATE


def test_too_much_is_cut_off_and_nonsense_is_refused(client):
    assert client.post("/api/people", content=b'{"name":"' + b"a" * 2_000_000 + b'"}').status_code == 413
    pieces = (b"a" * 500_000 for _ in range(10))  # without saying how much is coming
    assert client.post("/api/people", content=pieces, headers={"content-type": "application/json"}).status_code in (400, 413)
    assert client.put("/api/settings", json={"mic_id": "x" * 1000}).status_code == 422
    result = {"song_id": "starter-row", "score": 50, "shift": 0, "speed": 1, "difficulty": "easy"}
    for bad in ({"speed": 1e9}, {"shift": 10**9}, {"difficulty": "x" * 100}, {"song_id": "../../people"}):
        assert client.post("/api/history", json={**result, **bad}).status_code in (404, 422), bad
    for path in ("/api/songs/..%2f..%2fpeople", "/api/songs/starter-row%0a", "/..%2fdata%2fpeople.json", "/%2e%2e/README.md"):
        assert client.get(path).status_code == 404, path
