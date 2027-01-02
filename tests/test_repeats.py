"""Finding the tune under an ad-lib, with made-up voices."""

import numpy as np

from youcansing import align, audio, lyrics, process, repeats

TUNE = [60, 62, 64, 65, 67, 65, 64, 62]
WORDS = "seven small boats are sailing home again today".split()


def notes(pitches, at, each=0.5):
    return [{"start": at + i * each, "end": at + (i + 1) * each - 0.05, "midi": p} for i, p in enumerate(pitches)]


def voices(*parts, length=30):
    """parts: (notes, loudness)."""
    sound = np.random.default_rng(1).normal(0, 1e-4, length * audio.RATE)
    for sung, loud in parts:
        for n in sung:
            t = np.arange(int(n["start"] * audio.RATE), int(n["end"] * audio.RATE)) / audio.RATE
            hz = 440 * 2 ** ((n["midi"] - 69) / 12)
            sound[int(n["start"] * audio.RATE) :][: len(t)] += loud * sum(np.sin(2 * np.pi * hz * k * t) / k for k in range(1, 7))
    return repeats.Voices(np.stack([sound, sound]).astype(np.float32))


def line(at):
    words = [{"start": at + i * 0.5, "end": at + i * 0.5 + 0.4, "text": w} for i, w in enumerate(WORDS)]
    return {"start": at, "end": words[-1]["end"], "text": " ".join(WORDS), "words": words}


first, again, adlib = notes(TUNE, 2), notes(TUNE, 20), notes([73, 75, 73, 70, 75, 73], 20, 0.66)
lines = [line(2), line(20.3)]  # words are only timed roughly


def test_tune_is_found_under_an_adlib():
    fixed, changed = repeats.mend(first + adlib, lines, voices((first, 0.1), (again, 0.05), (adlib, 0.1)))
    assert changed
    assert [n["midi"] for n in fixed] == TUNE * 2
    assert np.allclose([n["start"] for n in fixed[8:]], [n["start"] for n in again], atol=0.05)


def test_a_line_sung_differently_stays():
    fixed, changed = repeats.mend(first + adlib, lines, voices((first, 0.1), (adlib, 0.1)))
    assert not changed and fixed == first + adlib


def test_the_odd_repeat_cannot_outvote_the_others():
    third = notes(TUNE, 10)
    sound = voices((first, 0.1), (third, 0.1), (again, 0.05), (adlib, 0.1))
    fixed, _ = repeats.mend(first + third + adlib, [line(2), line(10), line(20.2)], sound)
    assert [n["midi"] for n in fixed] == TUNE * 3


def test_published_times_are_moved_to_suit_the_recording():
    rows = [["one", f"word{chr(97 + i)}"] for i in range(8)]
    times = [(10.0 * i, 10.0 * i + 10) for i in range(8)]
    heard = [{"start": 10 * i + 3 + k, "end": 10 * i + 3.5 + k, "text": w} for i, row in enumerate(rows) for k, w in enumerate(row)]
    assert np.allclose([a for a, _ in align.fit_times(rows, heard, times)], [10 * i + 3 for i in range(8)])
    stretched = [{**w, "start": w["start"] * 1.3} for w in heard]
    assert align.fit_times(rows, stretched, times) is None  # another recording


def test_credits_are_not_sung():
    assert lyrics.spans([(1, "one two"), (5, ""), (9, "Shared via Some Player by somebody")], 12) == (["one two"], [(1, 5)])


def test_long_lines_break_at_brackets():
    row = [{"text": w} for w in "Seven boats are sailing home (all the boats go home, all the boats go home)".split()]
    parts = [" ".join(w["text"] for w in part) for part in process.split_row(row)]
    assert parts == ["Seven boats are sailing home", "(all the boats go home, all the boats go home)"]
    assert all(len(p) >= 3 for p in process.split_row([{"text": "la"}] * 13))
