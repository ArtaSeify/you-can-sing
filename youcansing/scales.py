"""Scales to practice, written the same way as the starter songs.

They're sung on do-re-mi, where "do" is always the first note of the scale, so
the names stay right when the key changes.
"""

NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
# What each step above "do" is called on the way up, and on the way down.
UP = ("do", "di", "re", "me", "mi", "fa", "fi", "sol", "le", "la", "te", "ti")
DOWN = ("do", "ra", "re", "me", "mi", "fa", "se", "sol", "le", "la", "te", "ti")

FIVE = (0, 2, 4, 5, 7)
MAJOR = (0, 2, 4, 5, 7, 9, 11, 12)
MINOR = (0, 2, 3, 5, 7, 8, 10, 12)
HARMONIC = (0, 2, 3, 5, 7, 8, 11, 12)
PENTATONIC = (0, 2, 4, 7, 9, 12)
MINOR_PENTATONIC = (0, 3, 5, 7, 10, 12)
BLUES = (0, 3, 5, 6, 7, 10, 12)
CHROMATIC = tuple(range(13))


# Going up by half steps, the notes in between are named as raised ones.
RAISED = {"me": "ri", "le": "si", "te": "li"}


def line(steps, beats=1, last=2, root=0):
    """One breath's worth of notes, holding the last."""
    out = []
    for i, step in enumerate(steps):
        near = steps[i + 1] - step if i + 1 < len(steps) else step - steps[i - 1]
        name = (UP if near > 0 else DOWN)[step % 12]
        if near == 1 and steps == CHROMATIC:
            name = RAISED.get(name, name)
        midi = 60 + root + step
        note = f"{NAMES[midi % 12]}{midi // 12 - 1}"
        out.append(f"{note}:{last if i == len(steps) - 1 else beats}:{name}")
    return " ".join(out)


def scale(key, title, level, bpm, lines, chord="C", chords=None):
    """Chords last as long as the lines, and every line fills whole bars."""
    full = []
    for text in lines:
        beats = sum(float(token.split(":")[1]) for token in text.split())
        rest = -beats % 4 or 4  # always time for a breath
        full.append((f"{text} r:{rest:g}", beats + rest))
    names = chords or [chord] * len(full)
    # The song ends with the last note, not with the rest after it.
    end = full[-1][0].rsplit(" ", 1)
    full[-1] = (end[0], full[-1][1] - float(end[1].split(":")[1]))
    return {
        "id": f"scale-{key}",
        "title": title,
        "level": level,
        "bpm": bpm,
        "scale": True,
        "lines": [text for text, _ in full],
        "chords": " ".join(f"{name}:{beats:g}" for name, (_, beats) in zip(names, full)),
    }


def up_and_down(steps):
    """Up, then down, then both again."""
    return [line(steps), line(steps[::-1])] * 2


def climb(steps, times):
    """The same pattern again and again, a half step higher each time."""
    return [line(steps + steps[-2::-1], 0.5, 2, root) for root in range(times)]


def jumps(steps):
    """From do to each note and back, a little farther each time."""
    pairs = [(0, step, 0) for step in steps[1:]]
    return [line(pair, 1, 1) for pair in pairs]


def thirds(steps):
    """do mi, re fa, mi sol…"""
    up = [s for pair in zip(steps, steps[2:]) for s in pair] + [steps[-2], steps[-1]]
    down = [s for pair in zip(steps[::-1], steps[-3::-1]) for s in pair] + [steps[1], steps[0]]
    return [line(up[:6]), line(up[6:]), line(down[:6]), line(down[6:])]


SCALES = [
    scale("five", "First five notes", 1, 80, up_and_down(FIVE)),
    scale("major", "Major scale", 1, 80, up_and_down(MAJOR)),
    scale("arpeggio", "Major arpeggio", 2, 80, [line((0, 4, 7, 12, 7, 4, 0))] * 4),
    scale("pentatonic", "Major pentatonic", 2, 84, up_and_down(PENTATONIC)),
    scale("minor", "Natural minor scale", 2, 80, up_and_down(MINOR), "Cm"),
    scale("climb", "Climbing five notes", 2, 84, climb(FIVE, 6), chords=NAMES[:6]),
    scale("minor-pentatonic", "Minor pentatonic", 3, 84, up_and_down(MINOR_PENTATONIC), "Cm"),
    scale("minor-arpeggio", "Minor arpeggio", 3, 80, [line((0, 3, 7, 12, 7, 3, 0))] * 4, "Cm"),
    scale("jumps", "Jumps from do", 3, 80, jumps(MAJOR)),
    scale("thirds", "Major scale in thirds", 4, 84, thirds(MAJOR)),
    scale("harmonic", "Harmonic minor scale", 4, 80, up_and_down(HARMONIC), "Cm"),
    scale("blues", "Blues scale", 4, 84, up_and_down(BLUES), "Cm"),
    scale("chromatic", "Chromatic scale", 5, 80, up_and_down(CHROMATIC), "C5"),
]
