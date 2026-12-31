import numpy as np

from singingapp import audio, fill, process

RATE = audio.RATE


def word(start, end):
    return {"text": "la", "start": start, "end": end}


def line(*words):
    return {"text": "la", "start": words[0]["start"], "end": words[-1]["end"], "words": list(words)}


def song(lines, notes, length=6.0):
    steps = int(length / 0.02)
    return {"duration": length, "notes": notes, "lines": lines, "lyrics": {"source": "lrclib"},
            "contour": {"hop": 0.02, "midi": [None] * steps}}  # fmt: skip


def voices(*spans, length=6.0):
    sound = np.zeros(int(length * RATE), np.float32)
    for a, b in spans:
        sound[int(a * RATE) : int(b * RATE)] = 0.2
    return np.stack([sound, sound])


def test_words_without_notes_get_them_from_all_the_voices(monkeypatch):
    class Finder:
        def find(self, piece):
            # Two notes, at 3.0 and 4.6 seconds into the song.
            begin = 3.0 - fill.NEAR - fill.AROUND
            return [{"start": 3.0 - begin, "end": 3.5 - begin, "midi": 60.0},
                    {"start": 4.6 - begin, "end": 5.0 - begin, "midi": 72.0}]  # fmt: skip

    monkeypatch.setattr(process, "note_finder", lambda report=None: Finder())
    monkeypatch.setattr(process, "track_pitch", lambda mono: (np.full(600, 60.2), 0.01))
    first = {"start": 1.0, "end": 1.5, "midi": 55.0}
    before = song([line(word(1.0, 1.5)), line(word(3.0, 3.5))], [first])
    after = fill.fill(before, voices((0.5, 5.5)))
    assert after["notes"][0] == first and len(after["notes"]) == 2  # nothing added away from the words
    assert abs(after["notes"][1]["start"] - 3.0) < 0.02 and after["notes"][1]["midi"] == 60.2
    assert not fill.missing(after)
    assert after["contour"]["midi"][160] == 60.2 and after["contour"]["midi"][60] is None
    assert before["notes"] == [first] and before["contour"]["midi"][160] is None


def test_lines_after_the_singing_stops_are_left_out_unless_written_by_hand():
    sung, unsung = line(word(1.0, 1.5)), line(word(4.0, 4.2), word(4.2, 4.5))
    before = song([sung, unsung], [{"start": 1.0, "end": 1.5, "midi": 55.0}])
    assert fill.fill(before, voices((0.5, 2.0)))["lines"] == [sung]
    assert fill.drop_unsung([sung, unsung], voices((0.5, 5.0))) == [sung, unsung]
