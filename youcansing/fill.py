"""Notes for words the lead singer's track is missing.

Notes come from the lead singer, picked out of all the voices. When people sing
together or take turns, that step can mistake whoever is singing for harmony and
leave them out. The lyrics come from all the voices, so words without notes show
where it happened. There, the notes are taken from all the voices instead.

Published lyrics can also hold lines this recording doesn't, such as repeats after
it has faded out. Those end up timed to silence, and are removed.
"""

import numpy as np

from . import audio, notes as notelib

NEAR = 0.1  # seconds a word may be from a note and still belong to it
SILENT = 0.003  # times the usual loudness of the voices (-50 dB)
AROUND = 1.5  # seconds of sound either side of the words, so the note model has context


def missing(analysis):
    """Words that no note goes with."""
    notes = analysis["notes"]
    starts = np.array([n["start"] for n in notes])
    ends = np.array([n["end"] for n in notes])
    return [
        word
        for line in analysis.get("lines") or []
        for word in line["words"]
        if not np.any((starts < word["end"] + NEAR) & (ends > word["start"] - NEAR))
    ]


def drop_unsung(lines, vocals):
    """Leave out lines that mostly fall where there is no voice at all."""
    mono = vocals.mean(0)
    limit = SILENT * np.sqrt(np.mean(mono**2))

    def silent(word):
        a = int(word["start"] * audio.RATE)
        sound = mono[a : max(a + 1000, int(word["end"] * audio.RATE))]
        return len(sound) == 0 or np.sqrt(np.mean(sound**2)) < limit

    return [line for line in lines if sum(map(silent, line["words"])) * 2 <= len(line["words"])]


def join(spans, gap):
    """Merge (start, end) pairs that are closer together than gap."""
    joined = []
    for a, b in sorted(spans):
        if joined and a - joined[-1][1] < gap:
            joined[-1][1] = max(joined[-1][1], b)
        else:
            joined.append([a, b])
    return joined


def fill(analysis, vocals, report=lambda fraction: None):
    """The analysis with notes and pitch added where words had none, and without unsung lines.

    vocals: all the voices.
    """
    from . import process

    if analysis.get("lines") and (analysis.get("lyrics") or {}).get("source") != "edited":
        analysis = {**analysis, "lines": drop_unsung(analysis["lines"], vocals)}
    words = missing(analysis)
    if not words:
        return analysis
    midi, hop = process.track_pitch(process.to_mono_16k(vocals))
    mono = vocals.mean(0)
    gaps = join([(w["start"] - NEAR, w["end"] + NEAR) for w in words], 0.5)
    found = []
    stretches = join([(max(0, a - AROUND), b + AROUND) for a, b in gaps], 0.5)
    model = process.note_finder(report)
    for number, (a, b) in enumerate(stretches):
        piece = mono[int(a * audio.RATE) : int(b * audio.RATE)]
        found += [{**n, "start": n["start"] + a, "end": n["end"] + a} for n in model.find(piece)]
        report((number + 1) / len(stretches))
    found = notelib.fit_to_contour(found, midi, hop)

    notes = list(analysis["notes"])
    contour = list(analysis["contour"]["midi"])
    step = analysis["contour"]["hop"]
    everyone = process.thin_contour(midi, hop, analysis["duration"])
    for note in found:
        middle = (note["start"] + note["end"]) / 2
        if not any(a <= middle <= b for a, b in gaps):
            continue
        if any(n["start"] < note["end"] and n["end"] > note["start"] for n in analysis["notes"]):
            continue
        notes.append(note)
        for i in range(int(note["start"] / step), min(int(note["end"] / step) + 1, len(contour), len(everyone))):
            # With several voices the pitch jumps between them; keep to the one the note follows.
            if contour[i] is None and everyone[i] is not None and abs(everyone[i] - note["midi"]) < 3:
                contour[i] = everyone[i]
    notes.sort(key=lambda n: n["start"])
    return {
        **analysis,
        "notes": notes,
        "contour": {"hop": step, "midi": contour},
        "phrases": notelib.split_phrases(notes),
        "range": notelib.note_range(notes),
    }
