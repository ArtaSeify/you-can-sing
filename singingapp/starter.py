"""Starter songs: tunes the app plays itself, with exact notes. They're written in starter_songs.py and scales.py."""

import os
import re
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from . import audio, store
from .notes import note_range
from .scales import SCALES
from .starter_songs import SONGS as TUNES

SONGS = TUNES + SCALES

VERSION = 1

STEPS = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def note_number(name):
    letter, sign, octave = re.match(r"([A-G])([#b]?)(\d)$", name).groups()
    return 12 * (int(octave) + 1) + STEPS[letter] + {"#": 1, "b": -1, "": 0}[sign]


def chord_notes(name, move=0):
    """The three notes of a chord, with the lowest between C3 and B3."""
    letter, kind = re.match(r"([A-G][#b]?)(m|5)?$", name).groups()
    root = 48 + (note_number(letter + "3") + move) % 12
    # "5" has no third, so it goes with every note of the chromatic scale.
    return root, root + {"m": 3, "5": 12, None: 4}[kind], root + 7


def score(song):
    """Notes, lyric lines, and chords with times in seconds."""
    beat = 60 / song["bpm"]
    move = song.get("move", 0)
    # Four beats of music before the singing, plus a bar shortened by any pickup.
    clock = first = 4 * beat
    notes, lines = [], []
    for text in song["lines"]:
        words, joining = [], False
        for token in text.split():
            parts = token.split(":")
            length = float(parts[1]) * beat
            if parts[0] != "r":
                syllable = parts[2]
                # Leave a sliver of air so repeated notes stay separate.
                end = clock + length - min(0.06, length * 0.15)
                notes.append(
                    {
                        "start": round(clock, 3),
                        "end": round(end, 3),
                        "midi": note_number(parts[0]) + move,
                    }
                )
                if not syllable or joining:
                    words[-1]["end"] = round(end, 3)
                    words[-1]["text"] += syllable.rstrip("-")
                else:
                    words.append(
                        {
                            "start": round(clock, 3),
                            "end": round(end, 3),
                            "text": syllable.rstrip("-"),
                        }
                    )
                if syllable:
                    joining = syllable.endswith("-")
            clock += length
        lines.append(
            {
                "start": words[0]["start"],
                "end": words[-1]["end"],
                "text": " ".join(w["text"] for w in words),
                "words": words,
            }
        )
    opening = song["chords"].split(":")[0]
    chords, at = [(opening, 0.0, first)], first + song.get("pickup", 0) * beat
    for token in song["chords"].split():
        name, beats = token.split(":")
        chords.append((name, at, float(beats) * beat))
        at += float(beats) * beat
    return notes, lines, chords, clock + 1.5


def _place(track, start, sound):
    a = int(start * audio.RATE)
    b = min(len(track), a + len(sound))
    track[a:b] += sound[: b - a]


def sing(midi, length):
    """A soft hummed tone that is easy to match."""
    t = np.arange(int((length + 0.05) * audio.RATE)) / audio.RATE
    freq = 440 * 2 ** ((midi - 69) / 12)
    phase = 2 * np.pi * freq * t + 0.05 * np.minimum(1, t / 0.4) * np.sin(2 * np.pi * 5 * t)
    wave = sum(a * np.sin(k * phase) for k, a in enumerate((1, 0.5, 0.28, 0.12, 0.06), 1))
    return 0.22 * wave * np.minimum(1, t / 0.03) * np.clip((length + 0.05 - t) / 0.06, 0, 1)


def pluck(midi, length):
    t = np.arange(int((length + 0.6) * audio.RATE)) / audio.RATE
    freq = 440 * 2 ** ((midi - 69) / 12)
    wave = sum(np.sin(2 * np.pi * k * freq * t) * np.exp(-t * (1.2 + k)) / k for k in range(1, 6))
    return wave * np.minimum(1, t / 0.004) * np.clip((length + 0.6 - t) / 0.3, 0, 1)


def build(song):
    folder = store.song_dir(song["id"])
    if (store.read_json(folder / "status.json") or {}).get("version") == VERSION:
        return
    notes, lines, chords, length = score(song)
    vocals = np.zeros(int(length * audio.RATE), dtype=np.float32)
    backing = np.zeros_like(vocals)
    for note in notes:
        _place(vocals, note["start"], sing(note["midi"], note["end"] - note["start"]))
    beat = 60 / song["bpm"]
    for name, start, duration in chords:
        root, third, fifth = chord_notes(name, song.get("move", 0))
        for i in range(int(round(duration / beat))):
            at = start + i * beat
            if i % 2 == 0:
                _place(backing, at, 0.2 * pluck(root - 12, beat * 2))
            for midi in (root, third, fifth) if i % 2 else (root,):
                _place(backing, at, 0.09 * pluck(midi, beat))
    folder.mkdir(parents=True, exist_ok=True)
    audio.save_flac(folder / "vocals.flac", np.stack([vocals, vocals]))
    audio.save_flac(folder / "backing.flac", np.stack([backing, backing]))
    contour = np.full(int(length / 0.02), np.nan)
    for note in notes:
        contour[int(note["start"] / 0.02) : int(note["end"] / 0.02)] = note["midi"]
    store.write_json(
        folder / "analysis.json",
        {
            "duration": round(length, 2),
            "notes": notes,
            "contour": {"hop": 0.02, "midi": [None if np.isnan(v) else v for v in contour]},
            "lines": lines,
            "phrases": [{"start": x["start"], "end": x["end"]} for x in lines],
            "range": note_range(notes),
        },
    )
    store.update_meta(
        song["id"],
        id=song["id"],
        title=song["title"],
        artist="Scale" if song.get("scale") else "Beginner+ song" if song["level"] >= 4 else "Starter song",
        starter=True,
        scale=song.get("scale", False),
        level=song["level"],
        created=0,
    )
    store.write_json(folder / "status.json", {"state": "ready", "version": VERSION})


def build_all():
    with ThreadPoolExecutor(min(6, os.cpu_count() or 1)) as pool:
        list(pool.map(build, SONGS))
