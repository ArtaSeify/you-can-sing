"""Notes for lines sung more than once, when something covers the tune in one of them.

Notes come from the lead singer, picked out of all the voices. When someone ad-libs
over a last chorus, that step can follow the ad-lib and lose the tune. The same words
earlier in the song show what the tune is, and the recording shows whether it's really
there under the ad-lib. Only then is it used, so a line sung differently on purpose stays.
"""

import bisect

import numpy as np

from . import audio, lyrics, notes as notelib

STEP = 0.02  # seconds
LOW, HIGH, FINE = 40, 90, 0.25  # semitones
RATE = audio.RATE // 2
WORDS = 4  # a line needs this many of the same words to be a repeat
CLOSE = 0.7  # semitones between notes that are the same
PRESENT, ABSENT = 0.6, 0.4  # how strongly a tune is heard here, next to where it came from
FAINT = 5.0  # dB; a tune heard less than this, anywhere, proves nothing
SHORTEST = 0.4  # seconds of different singing worth changing
OTHERS = (-6, -4, -3, -2, 2, 3, 4, 6)  # semitones away: pitches to compare with


class Voices:
    """How strongly each pitch sounds at each moment, however many people sing."""

    def __init__(self, vocals):
        from scipy.ndimage import maximum_filter1d, median_filter
        from scipy.signal import resample_poly, stft

        mono = resample_poly(vocals.mean(0), 1, 2).astype(np.float32)
        hop, size, bins = round(RATE * STEP), 4096, 8192
        parts = []
        grid = np.arange(LOW, HIGH + 29, FINE)
        where = 440 * 2 ** ((grid - 69) / 12) / (RATE / bins)
        below = where.astype(int)
        share = (where - below)[:, None]
        for a in range(0, len(mono), hop * 3000):  # a minute at a time, to spare memory
            piece = mono[max(0, a - size) : a + hop * 3000 + size]
            _, t, spectrum = stft(piece, RATE, nperseg=size, noverlap=size - hop, nfft=bins)
            first = round((a - max(0, a - size)) / hop)
            level = 20 * np.log10(np.abs(spectrum[:, first : first + 3000]).astype(np.float32) + 1e-7)
            parts.append(np.concatenate([level[below] * (1 - share) + level[below + 1] * share, level.max(0)[None]]))
        joined = np.concatenate(parts, 1)
        level, loudest = joined[:-1], joined[-1]
        level = level - median_filter(level, size=(21, 1))
        level = np.clip(maximum_filter1d(level, 3, axis=0), 0, 25)
        level[:, loudest < np.percentile(loudest, 95) - 45] = 0
        count = int((HIGH - LOW) / FINE) + 1
        above = [(round(12 * np.log2(k) / FINE), weight) for k, weight in ((1, 1), (2, 0.5), (3, 1), (5, 0.5))]
        # Running totals, so any stretch of time is one subtraction.
        strength = sum(level[a : a + count] * weight for a, weight in above) / 3
        self.total = np.concatenate([np.zeros((count, 1)), np.cumsum(strength, 1, dtype=np.float64)], 1)

    def hear(self, notes, later=0.0):
        """How much clearer these notes sound than others nearby, in dB. later: seconds to move them by."""
        size = self.total.shape[1] - 1
        sums, length = np.zeros(1 + len(OTHERS)), 0
        for note in notes:
            a = min(size, max(0, round((note["start"] + later) / STEP)))
            b = min(size, max(a + 1, round((note["end"] + later) / STEP)))
            rows = np.round((note["midi"] + np.array((0, *OTHERS)) - LOW) / FINE).astype(int)
            rows = np.clip(rows, 0, len(self.total) - 1)
            sums += self.total[rows, b] - self.total[rows, a]
            length += b - a
        return float((sums[0] - sums[1:].mean()) / length) if length else 0.0


def pairs(lines):
    """Stretches of the same words sung at two times: (start, end, start of the other)."""
    words = [[(key, w) for w in line["words"] for key in ["".join(lyrics.plain(w["text"]))] if key] for line in lines]
    found = []
    for i, ours in enumerate(words):
        for j, theirs in enumerate(words):
            if i == j:
                continue
            count = 0
            for (a, _), (b, _) in zip(ours, theirs):
                if a != b:
                    break
                count += 1
            if count >= WORDS:
                found.append((ours[0][1]["start"], ours[count - 1][1]["end"], theirs[0][1]["start"]))
    return found


def alike(note, others, later=0.0):
    """Whether most of a note is covered by the same pitch among others."""
    start, end = note["start"] + later, note["end"] + later
    same = sum(
        max(0, min(end, n["end"]) - max(start, n["start"])) for n in others if abs(n["midi"] - note["midi"]) < CLOSE
    )
    return same >= 0.5 * (end - start)


def agree(notes, tune):
    """Whether a tune has mostly these notes, or is silent too if there are none."""
    if not notes:
        return not tune
    return length([n for n in notes if alike(n, tune)]) > 0.6 * length(notes)


def octaves(ours, theirs):
    """Whether it's the same tune, only in another octave. Singers do that on purpose, and it scores the same."""
    folded = [{**n, "midi": n["midi"] + octave} for n in theirs for octave in (-24, -12, 12, 24)]
    return length([n for n in ours if alike(n, folded)]) > 0.5 * length(ours)


def moved(note, later):
    return {**note, "start": round(note["start"] + later, 3), "end": round(note["end"] + later, 3)}


def length(notes):
    return sum(n["end"] - n["start"] for n in notes)


def mend(notes, lines, voices):
    """The notes, with the tune from a repeat where it's there but was missed. Also the (start, end) of changes."""
    notes = sorted(notes, key=lambda n: n["start"])
    starts = [n["start"] for n in notes]

    def between(a, b):
        return notes[bisect.bisect_left(starts, a) : bisect.bisect_left(starts, b)]

    fixes, repeats = [], []
    for start, end, here in pairs(lines):
        tune = between(start - 0.15, end)
        if length(tune) < 1 or voices.hear(tune) < FAINT:
            continue
        # Words are only timed roughly. The tune itself says exactly how much later the repeat is.
        rough = here - start
        later = max(np.arange(rough - 1, rough + 1, STEP), key=lambda s: voices.hear(tune, s))
        # A long note over the line may have begun before it.
        own = [n for n in between(start + later - 2, end + later) if n["end"] > start + later + 0.15]
        repeats.append((start + later, end + later, [moved(n, later) for n in tune]))
        wrong = [moved(n, later) for n in tune if not alike(n, own, later)]
        extra = [n for n in own if not alike(n, tune, -later)]
        # Each stretch of different singing is judged by itself.
        for a, b in spans(wrong + extra):
            ours = [n for n in wrong if a <= n["start"] < b]
            theirs = [n for n in extra if a <= n["start"] < b]  # all of each, as spans() goes by whole notes
            if length(ours) < SHORTEST or octaves(ours, theirs):
                continue
            clear = voices.hear(ours, -later)
            there = voices.hear(ours)
            if clear < FAINT or there < max(FAINT, PRESENT * clear):
                continue  # sung differently here
            if theirs and voices.hear(theirs, -later) > ABSENT * max(FAINT, voices.hear(theirs)):
                continue  # both are sung both times, such as two voices in harmony
            fixes.append((there / clear, a, b, ours, theirs))

    done = []
    for _, a, b, ours, theirs in sorted(fixes, key=lambda f: -f[0]):
        if any(a < d and b > c for c, d in done):
            continue
        # Every repeat of the line has a say, so one odd repeat can't change the others.
        say = [[n for n in tune if n["start"] < b and n["end"] > a] for c, d, tune in repeats if min(b, d) - max(a, c) > 0.6 * (b - a)]
        if sum(agree(ours, tune) for tune in say) <= sum(agree(theirs, tune) for tune in say):
            continue
        kept = [n for n in notes if n not in theirs]
        ours = [n for n in ours if not any(n["start"] < k["end"] - 0.03 and n["end"] > k["start"] + 0.03 for k in kept)]
        if length(ours) < SHORTEST:
            continue
        notes = sorted(kept + ours, key=lambda n: n["start"])
        done.append((a, b))
    return notes, done


def spans(notes, gap=0.15):
    """Where these notes are, joined when they're close together."""
    joined = []
    for n in sorted(notes, key=lambda n: n["start"]):
        if joined and n["start"] - joined[-1][1] < gap:
            joined[-1][1] = max(joined[-1][1], n["end"])
        else:
            joined.append([n["start"], n["end"]])
    return joined


def repair(analysis, vocals):
    """The analysis with the tune put back in repeated lines. vocals: all the voices."""
    from . import process

    if not pairs(analysis.get("lines") or []):
        return analysis
    notes, changed = mend(analysis["notes"], analysis["lines"], Voices(vocals))
    if not changed:
        return analysis
    midi, hop = process.track_pitch(process.to_mono_16k(vocals))
    everyone = process.thin_contour(midi, hop, analysis["duration"])
    step = analysis["contour"]["hop"]
    contour = list(analysis["contour"]["midi"])
    for a, b in changed:
        inside = [n for n in notes if n["start"] < b and n["end"] > a]
        for i in range(int(a / step), min(int(b / step) + 1, len(contour), len(everyone))):
            # The pitch jumps between the voices; keep to the one the notes follow.
            near = any(
                n["start"] <= i * step <= n["end"] and everyone[i] is not None and abs(everyone[i] - n["midi"]) < 1.5
                for n in inside
            )
            contour[i] = everyone[i] if near else None
    return {
        **analysis, "notes": notes, "contour": {"hop": step, "midi": contour},
        "phrases": notelib.split_phrases(notes), "range": notelib.note_range(notes),
    }  # fmt: skip
