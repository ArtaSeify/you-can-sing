"""Timing known words, with made-up letter probabilities instead of the model."""

import numpy as np

from youcansing import align, details


def sing(script, length):
    """Scores as the model would give them. script: [(second, word)]."""
    scores = np.full((int(length / 0.02), len(align.LETTERS)), np.log(0.001), np.float32)
    scores[:, 0] = np.log(0.9)
    for at, word in script:
        for k, letter in enumerate(align.spell(word)):
            t = round(at / 0.02) + 3 * k
            scores[t] = np.log(0.001)
            scores[t, align.LETTERS.index(letter)] = np.log(0.9)
    return scores


def test_words_land_where_they_are_sung():
    script = [(2, "hello"), (2.6, "there"), (5, "hello"), (5.7, "again")]
    placed = align.place(sing(script, 8), [["Hello,", "there"], ["hello", "again!"]])
    assert np.allclose([w[0] for line in placed for w in line], [2, 2.6, 5, 5.7], atol=0.03)


def test_heard_words_choose_the_right_repeat():
    script = [(2, "la"), (2.5, "me"), (3, "so"), (10, "la"), (10.5, "me"), (11, "so")]
    heard = [{"start": t, "end": t + 0.3, "text": w} for t, w in script[3:]]
    placed = align.place(sing(script, 13), [["la", "me", "so"]], heard)
    assert np.allclose([w[0] for w in placed[0]], [10, 10.5, 11], atol=0.03)


def test_known_line_times_choose_the_right_repeat():
    script = [(6, "la"), (6.5, "me"), (10, "la"), (10.5, "me")]
    misheard = [{"start": t, "end": t + 0.3, "text": w} for t, w in script[:2]]
    placed = align.place(sing(script, 13), [["la", "me"]], misheard, [(9.6, 13)])
    assert np.allclose([w[0] for w in placed[0]], [10, 10.5], atol=0.03)


def test_other_writing_systems():
    assert align.spell("Déjà-vu!") == "dejavu"
    assert align.spell("한국") == "hanguk"
    assert align.spell("歌") == ""


def test_headings_are_not_sung():
    assert details.rows("[Verse 1]\n[00:12.00] one two\r\n\nthree") == ["one two", "three"]
