"""Turn a raw pitch track into a clean contour and a list of sung notes."""

import numpy as np

CHANGE_PENALTY = 4.0  # cost of moving to another note, in semitone-frames
MAX_GAP = 0.05  # seconds of silence bridged inside a note
MIN_NOTE = 0.09  # seconds; anything shorter is a slide or a glitch


def hz_to_midi(hz):
    hz = np.asarray(hz, dtype=float)
    out = np.full(hz.shape, np.nan)
    ok = hz > 0
    out[ok] = 69 + 12 * np.log2(hz[ok] / 440.0)
    return out


def _runs(mask):
    """Start and end (exclusive) of each run of True."""
    edges = np.diff(np.concatenate([[0], mask.astype(int), [0]]))
    return list(zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)))


def clean_contour(midi, hop):
    """Drop blips, bridge tiny gaps, and undo short octave jumps."""
    midi = np.array(midi, dtype=float)
    for a, b in _runs(np.isnan(midi)):
        if a > 0 and b < len(midi) and (b - a) * hop <= MAX_GAP:
            if abs(midi[b] - midi[a - 1]) < 3:
                midi[a:b] = np.linspace(midi[a - 1], midi[b], b - a + 2)[1:-1]
    half = max(1, int(round(0.2 / hop)))
    source = midi.copy()
    for i in np.flatnonzero(~np.isnan(source)):
        around = source[max(0, i - half) : i + half + 1]
        middle = np.nanmedian(around)
        for octave in (12, -12):
            if abs(source[i] - middle - octave) < 2:
                midi[i] = source[i] - octave
    for a, b in _runs(~np.isnan(midi)):
        if (b - a) * hop < 0.06:
            midi[a:b] = np.nan
    return midi


def tuning_offset(midi):
    """How far the recording sits from A440, in semitones (-0.5 to 0.5)."""
    voiced = midi[~np.isnan(midi)]
    if len(voiced) == 0:
        return 0.0
    return float(np.angle(np.mean(np.exp(2j * np.pi * voiced))) / (2 * np.pi))


def _best_path(values, grid):
    """Viterbi over semitones: stay on a note unless leaving clearly pays."""
    cost = np.minimum(np.abs(values[:, None] - grid[None, :]), 3.0)
    total = cost[0].copy()
    back = np.zeros(cost.shape, dtype=int)
    for i in range(1, len(values)):
        jump = int(np.argmin(total))
        stay = total <= total[jump] + CHANGE_PENALTY
        back[i] = np.where(stay, np.arange(len(grid)), jump)
        total = np.where(stay, total, total[jump] + CHANGE_PENALTY) + cost[i]
    path = np.empty(len(values), dtype=int)
    path[-1] = int(np.argmin(total))
    for i in range(len(values) - 1, 0, -1):
        path[i - 1] = back[i, path[i]]
    return path


def segment_notes(midi, hop):
    """Notes as dicts of start, end (seconds) and midi (float, in the song's tuning)."""
    offset = tuning_offset(midi)
    notes = []
    for a, b in _runs(~np.isnan(midi)):
        values = midi[a:b]
        grid = np.arange(np.floor(values.min()) - 1, np.ceil(values.max()) + 2) + offset
        path = _best_path(values, grid)
        cuts = [0, *(np.flatnonzero(np.diff(path)) + 1), len(path)]
        pieces = [[a + s, a + e, grid[path[s]]] for s, e in zip(cuts, cuts[1:])]
        for s, e, pitch in pieces:
            if (e - s) * hop >= MIN_NOTE:
                notes.append(
                    {
                        "start": round(float(s * hop), 3),
                        "end": round(float(e * hop), 3),
                        "midi": round(float(pitch), 2),
                    }
                )
    return drop_strays(notes)


def fit_to_contour(notes, midi, hop, gap=0.06, shortest=0.06):
    """Give model-found notes the pitch really sung, and end them when the voice stops."""
    fitted = []
    for note in notes:
        a = int(note["start"] / hop)
        b = max(a + 1, int(note["end"] / hop))
        values = midi[a:b]
        voiced = np.flatnonzero(~np.isnan(values))
        if len(voiced) * hop < shortest:
            continue
        run = max(np.split(voiced, np.flatnonzero(np.diff(voiced) * hop > gap) + 1), key=len)
        # The first moments of a note are often a slide up to it.
        sung = float(np.median(values[run][len(run) // 6 :]))
        pitch = sung if abs(sung - note["midi"]) < 1 else note["midi"]
        late = run[0] * hop
        fitted.append(
            {
                "start": round(note["start"] + (late if late >= 0.1 else 0), 3),
                "end": round(float((a + run[-1] + 1) * hop), 3),
                "midi": round(pitch, 2),
            }
        )
    return [n for n in fitted if n["end"] - n["start"] >= shortest]


def drop_strays(notes, short=0.25, leap=7, near=1.0):
    """Remove brief notes far from both neighbours: tracking errors, not singing."""
    kept = []
    for i, note in enumerate(notes):
        around = [
            other
            for other in notes[max(0, i - 1) : i] + notes[i + 1 : i + 2]
            if other["start"] - note["end"] < near and note["start"] - other["end"] < near
        ]
        far = around and all(abs(other["midi"] - note["midi"]) > leap for other in around)
        if not (far and note["end"] - note["start"] < short):
            kept.append(note)
    return kept


def split_phrases(notes, gap=0.6, longest=12.0):
    """Group notes between breaths, for looping when there are no lyrics."""
    phrases = []
    for note in notes:
        last = phrases[-1] if phrases else None
        if last and note["start"] - last["end"] < gap and note["end"] - last["start"] < longest:
            last["end"] = note["end"]
        else:
            phrases.append({"start": note["start"], "end": note["end"]})
    return phrases


def note_range(notes):
    """Lowest and highest notes that matter, ignoring the most extreme 2% of time."""
    if not notes:
        return None
    order = sorted(notes, key=lambda n: n["midi"])
    lengths = np.array([n["end"] - n["start"] for n in order])
    share = np.cumsum(lengths) / lengths.sum()
    low = order[int(np.searchsorted(share, 0.02))]["midi"]
    high = order[min(len(order) - 1, int(np.searchsorted(share, 0.98)))]["midi"]
    return {"low": low, "high": high}
