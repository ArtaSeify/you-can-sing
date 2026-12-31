"""Line sheet music up with a recording of the same song.

Every moment of the recording is matched to a moment of the sheet, allowing for
another key and tempo, drifting time, intros, solos, repeats, and skipped verses.
"""

import numpy as np

from . import notes as notelib
from . import sheet, store

STEP = 0.04  # seconds of recording per match step: a multiple of the contour hop
OUTSIDE_SUNG, OUTSIDE_QUIET = 0.34, 0.08  # cost of singing or silence that isn't in the sheet
JUMP = 2.0  # seconds of complete mismatch that starting somewhere else is worth
DRIFT = 0.12


def _frames(contour, step):
    """The sung pitch in each step, nan where nobody sings."""
    values = np.array([np.nan if v is None else v for v in contour["midi"]], float)
    per = max(1, round(step / contour["hop"]))
    values = values[: len(values) // per * per].reshape(-1, per)
    out = np.full(len(values), np.nan)
    sung = (~np.isnan(values)).sum(1) >= per * 0.4
    out[sung] = np.nanmedian(values[sung], axis=1)
    return out


def _sheet_frames(melody, length, scale, step):
    """Which note (or -1) the sheet has at each step when played `scale` times slower."""
    index = np.full(int(length * scale / step) + 1, -1)
    for i, note in enumerate(melody):
        a, b = round(note["start"] * scale / step), round(note["end"] * scale / step)
        index[a : max(a + 1, b)] = i
    return index


def _entries(index):
    """Steps where the singing may (re)start: after a rest, and every so often."""
    starts = np.zeros(len(index), bool)
    voiced = index >= 0
    starts[0] = True
    starts[1:] = voiced[1:] & ~voiced[:-1]
    return starts


def _costs(sung, pitches, key):
    """Cost of each sheet step for one moment of the recording; key: shape (K, 1)."""
    rest = np.isnan(pitches)
    if np.isnan(sung):
        return np.broadcast_to(np.where(rest, 0.05, 0.3), (len(key), len(pitches)))
    off = np.abs((sung - pitches - key + 6) % 12 - 6)
    return np.where(rest, 0.35, np.minimum(np.nan_to_num(off, nan=3.0), 3.0) / 3)


def _match(sung, index, melody, keys, trace, step):
    """Best total cost for each key, and the path (sheet step or -1) if trace is on."""
    pitch = np.array([n["midi"] for n in melody] + [np.nan], np.float32)
    pitches = pitch[index]
    jump = JUMP / step
    key = np.asarray(keys, np.float32)[:, None]
    entry = np.where(_entries(index), 0.0, np.inf).astype(np.float32)
    size = len(index)
    total = np.full((len(key), size), np.inf, np.float32)
    total[:, 0] = jump
    outside = np.zeros(len(key), np.float32)
    back = np.empty((len(sung), size), np.int32) if trace else None
    left = np.empty(len(sung), np.int32) if trace else None
    rows = np.arange(len(key))
    for t, value in enumerate(sung):
        here = total.argmin(1)
        lowest = total[rows, here]
        ahead = np.full_like(total, np.inf)
        ahead[:, 1:] = total[:, :-1]
        skip = np.full_like(total, np.inf)
        skip[:, 2:] = total[:, :-2] + DRIFT
        start = np.minimum(outside + jump / 2, lowest + jump)[:, None] + entry
        options = np.stack([ahead, total + DRIFT, skip, start])
        pick = options.argmin(0)
        new = np.take_along_axis(options, pick[None], 0)[0] + _costs(value, pitches, key)
        if trace:
            j = np.arange(size)
            jumped = here[0] if lowest[0] + jump < outside[0] + jump / 2 else -1
            back[t] = np.choose(pick[0], [j - 1, j, j - 2, np.full(size, jumped)])
            left[t] = here[0] if lowest[0] + jump / 2 < outside[0] else -1
        quiet = OUTSIDE_QUIET if np.isnan(value) else OUTSIDE_SUNG
        outside = np.minimum(outside, lowest + jump / 2) + quiet
        total = new
    cost = np.minimum(total.min(1), outside)
    if not trace:
        return cost, None
    path = np.empty(len(sung), np.int32)
    j = int(total[0].argmin()) if total[0].min() < outside[0] else -1
    for t in range(len(sung) - 1, -1, -1):
        path[t] = j
        j = int(back[t, j]) if j >= 0 else int(left[t])
    return cost, path


def match(music, part, analysis):
    """Sheet notes at the times they are sung in the recording.

    Returns None if the sheet doesn't seem to be this song.
    """
    melody = sheet.one_voice(music["parts"][part]["notes"])
    if len(melody) < 8:
        return None
    length = max(music["length"], melody[-1]["end"])
    if length > 240:  # verses after this are found by jumping back instead
        melody = [n for n in melody if n["end"] <= 240]
        length = 240
    # A quick look at every key and tempo, then a careful one at the most promising.
    coarse = _frames(analysis["contour"], 0.2)
    if np.isfinite(coarse).sum() < 30:
        return None
    results = []
    for scale in np.geomspace(0.5, 2.0, 21):
        index = _sheet_frames(melody, length, scale, 0.2)
        cost, _ = _match(coarse, index, melody, range(12), False, 0.2)
        results += [(c, scale, k) for k, c in enumerate(cost)]
    sung = _frames(analysis["contour"], 0.1)
    fine = []
    for _, rough, k in sorted(results)[:4]:
        for s in (rough * 0.975, rough * 1.01):
            index = _sheet_frames(melody, length, s, 0.1)
            fine.append((_match(sung, index, melody, [k], False, 0.1)[0][0], s, k))
    _, scale, key = min(fine)
    sung = _frames(analysis["contour"], STEP)
    index = _sheet_frames(melody, length, scale, STEP)
    _, path = _match(sung, index, melody, [key], True, STEP)

    at = np.where(path >= 0, index[path], -1)
    pitch = np.array([n["midi"] for n in melody] + [np.nan])[at]
    voiced = np.isfinite(sung)
    both = voiced & np.isfinite(pitch)
    if both.sum() < 40:
        return None
    raw = sung - pitch - key
    off = np.abs((raw + 6) % 12 - 6)
    agree = float((off[both] < 1).mean())
    cover = float(both.sum() / voiced.sum())
    octave = 12 * round(float(np.median(raw[both])) / 12)
    tuned = ((raw + 6) % 12 - 6)[both]
    tuning = float(np.median(tuned[np.abs(tuned) < 1])) if agree else 0.0

    placed = []
    run = None
    for t in range(len(path) + 1):
        now = at[t] if t < len(path) else -1
        again = t and t < len(path) and path[t] < path[t - 1]  # jumped back
        if run and (now != run[0] or again):
            placed.append((run[0], run[1] * STEP, t * STEP))
            run = None
        if now >= 0 and run is None:
            run = (now, t)
    onsets = np.array([n["start"] for n in analysis["notes"]])
    notes = []
    for i, start, end in placed:
        note = melody[i]
        if end - start < 0.3 * (note["end"] - note["start"]) * scale:
            continue
        if len(onsets):
            near = onsets[np.abs(onsets - start).argmin()]
            if abs(near - start) < 0.15 and near < end - 0.05 and (not notes or near > notes[-1]["start"] + 0.04):
                start = float(near)
        if notes and notes[-1]["end"] > start:
            notes[-1]["end"] = round(start, 3)
        notes.append(
            {
                "start": round(start, 3), "end": round(end, 3),
                "midi": round(note["midi"] + key + octave + tuning, 2),
                "id": note["id"], "text": note["text"], "inside": note["inside"],
            }
        )  # fmt: skip
    notes = [n for n in notes if n["end"] - n["start"] >= 0.05]

    def times(marks):
        """When the recording passes these moments of the sheet."""
        found = []
        steps = np.round(np.asarray(marks) * scale / STEP).astype(int)
        wanted = set(steps.tolist())
        for t in range(1, len(path)):
            if path[t] < 0 or path[t - 1] < 0 or not 0 < path[t] - path[t - 1] <= 2:
                continue
            if wanted.intersection(range(path[t - 1] + 1, path[t] + 1)):
                found.append(round(t * STEP, 2))
        return found

    return {
        "notes": notes, "agree": round(agree, 3), "cover": round(cover, 3), "key": (key + 6) % 12 - 6,
        "beats": times(music["beats"]), "bars": times(music.get("bars", [])),
    }  # fmt: skip


def good_enough(found):
    return bool(found) and found["agree"] >= 0.62 and found["cover"] >= 0.45


def apply(folder, analysis, part=None):
    """The analysis with an attached sheet's notes, and details about the match."""
    source = next(folder.glob("sheet.*"))
    music = sheet.load(source)
    parts = music["parts"]
    if part is None or not 0 <= part < len(parts):
        part = sheet.pick_melody(parts)
    found = match(music, part, analysis)
    info = {"parts": [p["name"] for p in parts], "part": part}
    if not good_enough(found):
        return None, {**info, **{k: found[k] for k in ("agree", "cover") if found}}
    notes = found["notes"]
    # Singing that isn't on the sheet, such as ad-libs, keeps its detected notes.
    extra = [
        n for n in analysis["notes"]
        if not any(m["start"] - 0.1 < n["end"] and m["end"] + 0.1 > n["start"] for m in notes)
    ]  # fmt: skip
    merged = sorted([*notes, *extra], key=lambda n: n["start"])
    result = {
        **analysis, "notes": merged, "beats": found["beats"], "bars": found["bars"],
        "phrases": notelib.split_phrases(merged), "range": notelib.note_range(merged),
    }  # fmt: skip
    words = sheet.words_of(notes)
    # Only trust the sheet's words over ones that were merely heard.
    if len(words) >= 20 and (analysis.get("lyrics") or {}).get("source", "heard") in ("heard", "none"):
        result["lines"] = sheet.lines_of(words)
        result["lyrics"] = {"source": "sheet"}
    return result, {**info, **{k: found[k] for k in ("agree", "cover", "key")}}


def save(folder, analysis):
    """Write a fresh analysis, putting any attached sheet back on top of it."""
    store.write_json(folder / "detected.json", analysis)
    if next(folder.glob("sheet.*"), None):
        meta = store.read_json(folder / "meta.json") or {}
        result, _ = apply(folder, analysis, (meta.get("attached") or {}).get("part"))
        analysis = result or analysis
    store.write_json(folder / "analysis.json", analysis)
