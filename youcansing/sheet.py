"""Sheet music (MusicXML or MIDI) into a singable song.

Both formats are read into the same shape: a list of parts, each with a name,
notes (start and end in seconds, midi, syllable) and a count of sung syllables,
plus chord symbols. One part becomes the melody and the rest the backing.
"""

import io
import math
import re
import threading
import zipfile
from functools import lru_cache
from pathlib import Path
from xml.etree import ElementTree

import numpy as np

from . import audio, limits, store
from .notes import note_range, split_phrases
from .starter import STEPS, _place, pluck, sing

XML_TYPES = {".musicxml", ".xml", ".mxl"}
MIDI_TYPES = {".mid", ".midi", ".kar"}
TYPES = XML_TYPES | MIDI_TYPES

MAX_XML = limits.MAX_SHEET
MAX_NOTES = 100_000
MAX_VOICES = 100
MAX_BEATS = 50_000
MAX_MEASURES = 3000  # after repeats, so a broken file can't loop forever
MAX_SECONDS = 15 * 60
DEFAULT_BPM = 100.0
_drawing = threading.Lock()
LEAD = 2.0  # at least this many seconds before the first sung note

CHORDS = {
    "major": (0, 4, 7), "minor": (0, 3, 7), "augmented": (0, 4, 8), "diminished": (0, 3, 6),
    "dominant": (0, 4, 7, 10), "major-seventh": (0, 4, 7, 11), "minor-seventh": (0, 3, 7, 10),
    "diminished-seventh": (0, 3, 6, 9), "augmented-seventh": (0, 4, 8, 10),
    "half-diminished": (0, 3, 6, 10), "major-minor": (0, 3, 7, 11), "major-sixth": (0, 4, 7, 9),
    "minor-sixth": (0, 3, 7, 9), "dominant-ninth": (0, 4, 7, 10, 14),
    "major-ninth": (0, 4, 7, 11, 14), "minor-ninth": (0, 3, 7, 10, 14),
    "suspended-second": (0, 2, 7), "suspended-fourth": (0, 5, 7), "power": (0, 7),
}  # fmt: skip


class SheetError(ValueError):
    """A problem worth showing to the person who added the file."""


# --- MusicXML


def read_xml(path: Path):
    """The parsed score, from plain or zipped MusicXML."""
    data = path.read_bytes()
    if data[:2] == b"PK":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                names = [n for n in archive.namelist() if not n.startswith("META-INF")]
                name = next(n for n in names if n.lower().endswith((".xml", ".musicxml")))
                if archive.getinfo(name).file_size > MAX_XML:
                    raise SheetError("This sheet music file is too big.")
                data = archive.read(name)
        except (zipfile.BadZipFile, StopIteration, KeyError):
            raise SheetError("This file has no sheet music inside.") from None
    try:
        root = ElementTree.fromstring(data)
    except (ElementTree.ParseError, ValueError, LookupError):
        raise SheetError("This file isn't readable sheet music.") from None
    if root.tag != "score-partwise":
        raise SheetError("This kind of file isn't supported. Export it as MusicXML and try again.")
    # Our own ids tie the notes we play to the notes drawn on the page.
    for i, note in enumerate(root.iter("note")):
        note.set("id", f"n{i}")
        if i >= MAX_NOTES:
            raise SheetError("This sheet music file is too big.")
    return root


def _number(element, tag, default=0.0):
    try:
        value = float(element.findtext(tag, default))
    except ValueError:
        return default
    return value if math.isfinite(value) else default


def _pitch(note):
    pitch = note.find("pitch")
    if pitch is None:
        return None
    step = STEPS.get(pitch.findtext("step", ""))
    if step is None:
        return None
    midi = 12 * (int(_number(pitch, "octave", 4)) + 1) + step + round(_number(pitch, "alter"))
    return midi if 0 <= midi <= 127 else None


def _syllables(note):
    """Verse number to (text, continues the word before)."""
    found = {}
    for order, lyric in enumerate(note.findall("lyric"), 1):
        text = "".join(e.text or "" for e in lyric if e.tag in ("text", "elision"))
        # "1. Im" is a verse number and a word; "Be- fore" is one word written as two.
        text = re.sub(r"^\s*\d+\s*[.)]\s*", "", text)
        text = " ".join(re.sub(r"(\w)-\s+(?=\w)", r"\1", text).split())
        if text:
            number = re.sub(r"\D", "", lyric.get("number", "")) or order
            found.setdefault(int(number), (text, lyric.findtext("syllabic") in ("middle", "end")))
    return found


def _read_part(part):
    """Measures with positions in quarter notes from the start of each measure."""
    measures = []
    divisions, transpose = 1.0, 0
    for xml in part.findall("measure"):
        measure = {
            "notes": [], "chords": [], "tempos": [], "length": 0.0, "beats": None, "forward": False,
            "backward": 0, "ending": None, "ending_stops": False, "marks": set(),
        }  # fmt: skip
        at = previous = 0.0
        for item in xml:
            if item.tag == "attributes":
                divisions = _number(item, "divisions", divisions) or 1.0
                change = item.find("transpose")
                if change is not None:
                    transpose = round(
                        _number(change, "chromatic") + 12 * _number(change, "octave-change")
                    )
                time = item.find("time")
                if time is not None and time.find("beats") is not None:
                    beats = re.findall(r"\d+", time.findtext("beats", "4"))
                    kind = _number(time, "beat-type", 4) or 4
                    measure["beats"] = sum(map(int, beats)) * 4 / kind
            elif item.tag == "backup":
                at = max(0.0, at - _number(item, "duration") / divisions)
            elif item.tag == "forward":
                at += _number(item, "duration") / divisions
            elif item.tag == "note":
                length = _number(item, "duration") / divisions
                together = item.find("chord") is not None
                start = previous if together else at
                pitch = _pitch(item)
                if pitch is not None and length > 0 and item.find("cue") is None:
                    ties = {t.get("type") for t in item.findall("tie")}
                    measure["notes"].append(
                        {
                            "at": start,
                            "length": length,
                            "midi": pitch + transpose,
                            "voice": item.findtext("voice", "1"),
                            "staff": item.findtext("staff", "1"),
                            "tied": "stop" in ties,
                            "id": item.get("id"),
                            "lyrics": _syllables(item),
                        }
                    )
                if not together:
                    previous = at
                    at += length
            elif item.tag == "harmony":
                chord = _read_chord(item)
                offset = _number(item, "offset") / divisions
                measure["chords"].append((max(0.0, at + offset), chord))
            elif item.tag == "barline":
                _read_barline(item, measure)
            sounds = [item] if item.tag == "sound" else item.findall("sound")
            for sound in sounds:
                if _positive(sound.get("tempo")):
                    measure["tempos"].append((at, float(sound.get("tempo"))))
                for mark in ("dacapo", "dalsegno", "segno", "coda", "tocoda", "fine"):
                    if sound.get(mark):
                        measure["marks"].add(mark)
            if item.tag == "direction" and not any(s.get("tempo") for s in sounds):
                bpm = _metronome(item)
                if bpm:
                    measure["tempos"].append((at, bpm))
            measure["length"] = max(measure["length"], at)
        measures.append(measure)
    return measures


def _positive(text):
    try:
        return 10 < float(text) < 600
    except (TypeError, ValueError):
        return False


def _metronome(direction):
    mark = direction.find("direction-type/metronome")
    if mark is None or not _positive(mark.findtext("per-minute")):
        return None
    unit = {"whole": 4, "half": 2, "quarter": 1, "eighth": 0.5, "16th": 0.25}
    size = unit.get(mark.findtext("beat-unit", "quarter"), 1)
    if mark.find("beat-unit-dot") is not None:
        size *= 1.5
    return float(mark.findtext("per-minute")) * size


def _read_chord(item):
    root = item.find("root")
    kind = item.findtext("kind", "major")
    if root is None or kind == "none":
        return None
    base = STEPS.get(root.findtext("root-step", "C"), 0) + round(_number(root, "root-alter"))
    shape = CHORDS.get(kind)
    if shape is None:
        shape = CHORDS["minor" if kind.startswith("minor") else "dominant"]
    bass = item.find("bass")
    low = base
    if bass is not None:
        low = STEPS.get(bass.findtext("bass-step", "C"), 0) + round(_number(bass, "bass-alter"))
    return {"root": base % 12, "bass": low % 12, "shape": shape}


def _read_barline(item, measure):
    repeat = item.find("repeat")
    if repeat is not None:
        if repeat.get("direction") == "forward":
            measure["forward"] = True
        else:
            times = repeat.get("times", "")
            measure["backward"] = max(2, int(times)) if times.isdigit() else 2
    ending = item.find("ending")
    if ending is not None:
        if ending.get("type") == "start":
            numbers = {int(n) for n in re.findall(r"\d+", ending.get("number", "1"))}
            measure["ending"] = numbers or {1}
        else:
            measure["ending_stops"] = True


def _merge_marks(parts):
    """Repeats, tempos, and so on are often written in one part only; share them."""
    count = max(len(p) for p in parts)
    shared = []
    beats, open_ending = 4.0, None
    for i in range(count):
        here = [p[i] for p in parts if i < len(p)]
        beats = next((m["beats"] for m in here if m["beats"]), beats)
        ending = next((m["ending"] for m in here if m["ending"]), None) or open_ending
        stops = any(m["ending_stops"] for m in here)
        shared.append(
            {
                "forward": any(m["forward"] for m in here),
                "backward": max(m["backward"] for m in here),
                "ending": ending,
                "marks": set().union(*(m["marks"] for m in here)),
                "tempos": sorted({t for m in here for t in m["tempos"]}),
                "length": max(m["length"] for m in here) or beats,
                "beats": beats,
            }
        )
        open_ending = None if stops else ending
    return shared


def unfold(measures):
    """The order measures are played in, following repeats, endings, and D.C./D.S."""
    order = []
    i = start = 0
    turn = 1
    jumped = False
    segno = next((k for k, m in enumerate(measures) if "segno" in m["marks"]), 0)
    coda = next((k for k, m in enumerate(measures) if "coda" in m["marks"]), None)
    while i < len(measures) and len(order) < MAX_MEASURES:
        m = measures[i]
        if m["forward"] and i != start:
            start, turn = i, 1
        if m["ending"]:
            wanted = not m["backward"] if jumped else turn in m["ending"]
            if not wanted:
                i += 1
                continue
        elif i and measures[i - 1]["ending"] and i != start:
            start, turn = i, 1  # past the endings, so this is a new section
        order.append(i)
        if jumped and "fine" in m["marks"]:
            break
        if jumped and "tocoda" in m["marks"] and coda is not None and coda > i:
            i = coda
            continue
        if m["backward"] and not jumped:
            last = m["backward"]
            if m["ending"]:
                last = max(last, max(m["ending"]) + 1)
            if turn < last:
                turn += 1
                i = start
                continue
            start, turn = i + 1, 1
        if not jumped and m["marks"] & {"dacapo", "dalsegno"}:
            jumped = True
            i = start = segno if "dalsegno" in m["marks"] else 0
            turn = 1
            continue
        i += 1
    return order


def _check_length(seconds, beats):
    """A few bytes can claim to be days of music."""
    if not (seconds <= 2 * MAX_SECONDS and beats <= MAX_BEATS):
        raise SheetError("This sheet music is too long.")


def load_xml(path: Path, bpm=None):
    root = read_xml(path)
    names = {
        p.get("id"): " ".join((p.findtext("part-name") or "").split()) for p in root.findall("part-list/score-part")
    }
    xml_parts = root.findall("part")
    raw = [_read_part(p) for p in xml_parts]
    if not raw or not any(raw):
        raise SheetError("This sheet music is empty.")
    shared = _merge_marks(raw)
    order = unfold(shared)

    verses = max((v for p in raw for m in p for n in m["notes"] for v in n["lyrics"]), default=1)
    # Hymns and folk songs print several verses under music written once.
    if len(order) == len(shared) and 1 < verses <= 8:
        order = order * verses

    first = next((t for m in shared for _, t in m["tempos"]), None)
    scale = bpm / (first or DEFAULT_BPM) if bpm else 1.0
    tempo = (first or DEFAULT_BPM) * scale
    clock = 0.0
    plays = []  # (measure, how many times it has been played, its time function)
    counts = [0] * len(shared)
    for i in order:
        counts[i] += 1
        points = [(0.0, clock, tempo)]
        for at, value in shared[i]["tempos"]:
            where, when, old = points[-1]
            at = min(at, shared[i]["length"])
            points.append((at, when + (at - where) * 60 / old, value * scale))
        tempo = points[-1][2]

        def when(at, points=points):
            where, start, speed = next(p for p in reversed(points) if p[0] <= at + 1e-9)
            return start + (at - where) * 60 / speed

        plays.append((i, counts[i], when))
        clock = when(shared[i]["length"])
        if clock > MAX_SECONDS:
            break
    _check_length(clock, clock * tempo / 60)

    parts = []
    for xml, measures in zip(xml_parts, raw):
        for name, notes in _split_voices(names.get(xml.get("id")) or "", measures, plays):
            parts.append({"name": name, "notes": notes})
    chords = []
    for i, _, when in plays:
        for measures in raw:
            if i < len(measures) and measures[i]["chords"]:
                chords += [(when(min(at, shared[i]["length"])), c) for at, c in measures[i]["chords"]]
                break
    beats, bars = [], []
    for i, _, when in plays:
        bars.append(when(0))
        size = 1.5 if shared[i]["beats"] % 1.5 == 0 and shared[i]["beats"] != 3 else 1.0
        beats += [when(b) for b in np.arange(0, shared[i]["length"] - 0.01, size)]
    return {
        "parts": [p for p in parts if p["notes"]],
        "chords": chords,
        "beats": beats,
        "bars": bars,
        "length": clock,
        "bpm": round(first or DEFAULT_BPM),
        "title": (root.findtext("work/work-title") or root.findtext("movement-title") or "").strip(),
        "artist": _creators(root),
    }


def _creators(root):
    names = [(c.text or "").strip() for c in root.findall("identification/creator")]
    return ", ".join(dict.fromkeys(n for n in names if n))


def _split_voices(name, measures, plays):
    """Each voice of a part, as played notes. Two singers can share one staff."""
    voices = {}
    for m in measures:
        for n in m["notes"]:
            voices.setdefault((n["staff"], n["voice"]), None)
    if len(voices) > MAX_VOICES:
        raise SheetError("This sheet music has too many voices.")
    for index, key in enumerate(sorted(voices), 1):
        notes = []
        for i, turn, when in plays:
            if i >= len(measures):
                continue
            here = [n for n in measures[i]["notes"] if (n["staff"], n["voice"]) == key]
            has = {v for n in here for v in n["lyrics"]}
            verse = turn if turn in has else min(has, default=1)
            for n in here:
                start, end = when(n["at"]), when(n["at"] + n["length"])
                if n["tied"]:
                    held = next(
                        (
                            o
                            for o in reversed(notes[-12:])
                            if o["midi"] == n["midi"] and abs(o["end"] - start) < 0.02
                        ),
                        None,
                    )
                    if held:
                        held["end"] = end
                        continue
                text, inside = n["lyrics"].get(verse, (None, False))
                notes.append(
                    {
                        "start": start, "end": end, "midi": n["midi"], "id": n["id"],
                        "text": text, "inside": inside,
                    }
                )  # fmt: skip
        label = f"{name or 'Part'} {index}" if len(voices) > 1 else name or "Melody"
        yield label, notes


# --- MIDI


def load_midi(path: Path, bpm=None):
    import mido

    try:
        midi = mido.MidiFile(path, clip=True)
    except Exception:
        raise SheetError("This MIDI file couldn't be read.") from None
    if midi.type == 2 or midi.ticks_per_beat <= 0:
        raise SheetError("This kind of MIDI file isn't supported.")

    tempos = [(0, 500000)]
    for track in midi.tracks:
        tick = 0
        for event in track:
            tick += event.time
            if event.type == "set_tempo" and event.tempo > 0:
                tempos.append((tick, event.tempo))
    tempos.sort(key=lambda t: t[0])
    if len(tempos) > 1 and tempos[1][0] == 0:
        tempos.pop(0)
    first = 60e6 / tempos[0][1]
    scale = first / bpm if bpm else 1.0
    points = [(0, 0.0, tempos[0][1])]
    for tick, value in tempos[1:]:
        t0, s0, old = points[-1]
        points.append((tick, s0 + (tick - t0) * old / midi.ticks_per_beat / 1e6, value))
    ticks = [p[0] for p in points]

    def when(tick):
        t0, s0, value = points[int(np.searchsorted(ticks, tick, "right")) - 1]
        return (s0 + (tick - t0) * value / midi.ticks_per_beat / 1e6) * scale

    parts, words = {}, []
    end = 0
    for number, track in enumerate(midi.tracks):
        tick, open_notes = 0, {}
        for event in track:
            tick += event.time
            # Plain text at the very start is usually a title, not a word to sing.
            sung = event.type == "lyrics" or (event.type == "text" and tick > 0)
            if sung and event.text[:1] not in ("", "@", "%"):
                words.append((tick, event.text, event.type))
            if event.type not in ("note_on", "note_off") or event.channel == 9:
                continue
            key = (event.channel, event.note)
            if key in open_notes:
                part = parts.setdefault(
                    (number, event.channel), {"name": track.name.strip("\0 "), "notes": []}
                )
                start = open_notes.pop(key)
                if tick > start:
                    part["notes"].append(
                        {"start": when(start), "end": when(tick), "midi": event.note,
                         "id": None, "text": None, "inside": False}
                    )  # fmt: skip
                    end = max(end, tick)
            if event.type == "note_on" and event.velocity > 0:
                open_notes[key] = tick
    found = []
    for i, part in enumerate(parts.values(), 1):
        part["notes"].sort(key=lambda n: (n["start"], -n["midi"]))
        found.append({**part, "name": part["name"] or f"Track {i}"})
    if any(kind == "lyrics" for *_, kind in words):
        words = [w for w in words if w[2] == "lyrics"]
    if len(words) >= 8:
        _attach_words(found, [(when(t), text) for t, text, _ in words])
    count = int(end / midi.ticks_per_beat) + 1
    _check_length(when(end), count)
    return {
        "parts": found,
        "chords": [],
        "beats": [when(b * midi.ticks_per_beat) for b in range(count)],
        "length": when(end),
        "bpm": round(first),
        "title": "",
        "artist": "",
    }


def _attach_words(parts, words):
    """Give the syllables to the part whose notes start when they do."""

    def matches(part):
        starts = np.array([n["start"] for n in part["notes"]])
        return sum(np.abs(starts - t).min() < 0.06 for t, _ in words)

    best = max(parts, key=matches, default=None)
    if best is None or matches(best) < len(words) * 0.5:
        return
    before = " "
    for t, text in words:
        note = min(best["notes"], key=lambda n: abs(n["start"] - t))
        clean = text.strip("\\/ \r\n-")
        if abs(note["start"] - t) < 0.1 and clean and not note["text"]:
            # Karaoke files start a new word with a space or a line mark.
            fresh = before[-1:].isspace() or text[:1] in " \\/\r\n"
            note.update(text=clean, inside=not fresh)
        before = text


# --- From notes to a song


def load(path: Path, bpm=None):
    music = (load_midi if path.suffix.lower() in MIDI_TYPES else load_xml)(path, bpm)
    if not music["parts"]:
        raise SheetError("There are no notes in this file.")
    return music


def pick_melody(parts):
    """The part people sing: the one with lyrics, or named like a voice, or on top."""

    def rank(part):
        notes = part["notes"]
        words = sum(n["text"] is not None for n in notes)
        named = re.search(r"voice|vocal|voix|stimme|canto|lead|sing|melod|sopran", part["name"], re.I)
        overlaps = sum(a["end"] > b["start"] + 0.05 for a, b in zip(notes, notes[1:]))
        single = 1 - overlaps / len(notes)
        return (words > 5, words if words > 5 else 0, bool(named), single > 0.9, _middle(notes))

    return max(range(len(parts)), key=lambda i: rank(parts[i]))


def _middle(notes):
    return float(np.median([n["midi"] for n in notes])) if len(notes) > 7 else 0.0


def one_voice(notes):
    """At most one note at a time: the top note of a chord, cut off by the next."""
    line = []
    for note in sorted(notes, key=lambda n: (n["start"], -n["midi"])):
        note = dict(note)
        if line and note["start"] - line[-1]["start"] < 0.03:
            line[-1]["text"] = line[-1]["text"] or note["text"]
            continue
        if line and line[-1]["end"] > note["start"]:
            line[-1]["end"] = note["start"]
        line.append(note)
    return [n for n in line if n["end"] - n["start"] > 0.04]


def words_of(melody):
    """Whole words with times. Notes without a syllable carry the last word on."""
    words = []
    for note in melody:
        if note["text"]:
            split = words and words[-1]["text"][-1:] == "-" and len(words[-1]["text"]) > 1
            if split and not note["inside"]:  # typed as "Be-" and "fore"
                words[-1]["text"] = words[-1]["text"][:-1]
            if words and (note["inside"] or split):
                words[-1]["text"] += note["text"]
                words[-1]["end"] = note["end"]
            else:
                words.append({"start": note["start"], "end": note["end"], "text": note["text"]})
        elif words and note["start"] - words[-1]["end"] < 0.25:
            words[-1]["end"] = note["end"]
    return [
        {"start": round(w["start"], 2), "end": round(w["end"], 2), "text": w["text"]} for w in words
    ]


def lines_of(words):
    """Lyric lines, broken where a singer would: at rests, punctuation, and capitals."""
    # Where nouns are capitalised, as in German, capitals say nothing about lines.
    capitals = sum(w["text"][:1].isupper() for w in words) < 0.25 * len(words)
    groups = []
    for word in words:
        line = groups[-1] if groups else []
        capital = capitals and word["text"][:1].isupper() and not re.match(r"I\b", word["text"])
        if line and not (
            word["start"] - line[-1]["end"] > 0.3
            or (len(line) >= 3 and line[-1]["text"][-1] in ",.;:?!")
            or (len(line) >= 3 and capital)
            or len(line) >= 10
        ):
            line.append(word)
        else:
            groups.append([word])
    return [
        {
            "start": g[0]["start"],
            "end": g[-1]["end"],
            "text": " ".join(w["text"] for w in g),
            "words": g,
        }
        for g in groups
    ]


@lru_cache(maxsize=4096)
def _string(midi, hundredths):
    return pluck(midi, hundredths / 100).astype(np.float32)


def _tick():
    t = np.arange(int(0.05 * audio.RATE)) / audio.RATE
    return 0.12 * np.sin(2 * np.pi * 1500 * t) * np.exp(-t * 90)


def backing_track(music, others, melody, total, lead):
    track = np.zeros(int(total * audio.RATE), dtype=np.float32)
    beats = [b + lead for b in music["beats"]]
    for part in others:
        for note in part["notes"]:
            length = min(note["end"] - note["start"], 4.0)
            _place(track, note["start"] + lead, 0.12 * _string(note["midi"], round(length * 100)))
    if not any(p["notes"] for p in others):
        changes = [(at + lead, chord) for at, chord in music["chords"]]
        for i, at in enumerate(beats):
            chord = next((c for t, c in reversed(changes) if t <= at + 0.02), None)
            gap = beats[i + 1] - at if i + 1 < len(beats) else 0.6
            fresh = any(abs(t - at) < 0.02 for t, _ in changes)
            if not changes:
                _place(track, at, _tick())
            elif chord and (i % 2 == 0 or fresh):
                _place(track, at, 0.2 * _string(36 + chord["bass"], round(gap * 200)))
            if chord:
                for step in chord["shape"]:
                    _place(track, at, 0.07 * _string(48 + chord["root"] + step, round(gap * 100)))
    if lead:
        # Count in on the beat, with the first note to pitch from.
        gap = beats[1] - beats[0] if len(beats) > 1 else 0.6
        for i in range(1, int(lead / gap + 0.01) + 1):
            _place(track, lead - i * gap, _tick())
        _place(track, 0, 0.3 * _string(melody[0]["midi"], 100))
    peak = float(np.abs(track).max(initial=0))
    return track * min(1.0, 0.8 / peak) if peak else track


def build(folder: Path, source: Path, part=None, bpm=None):
    """Write the melody, backing, and analysis. Returns what the song's details need."""
    music = load(source, bpm)
    parts = music["parts"]
    chosen = part if part is not None and 0 <= part < len(parts) else pick_melody(parts)
    melody = one_voice(parts[chosen]["notes"])
    if not melody:
        raise SheetError("That part has nothing to sing.")
    others = [p for i, p in enumerate(parts) if i != chosen]

    lead = 0.0
    if melody[0]["start"] < LEAD:
        beats = music["beats"]
        gap = beats[1] - beats[0] if len(beats) > 1 else 0.6
        lead = gap * max(4, np.ceil(LEAD / gap))
    for note in melody:
        length = note["end"] - note["start"]
        # Leave a sliver of air so repeated notes stay separate.
        note["end"] = round(note["end"] + lead - min(0.05, length * 0.15), 3)
        note["start"] = round(note["start"] + lead, 3)
    total = music["length"] + lead + 1.5

    vocals = np.zeros(int(total * audio.RATE), dtype=np.float32)
    for note in melody:
        _place(vocals, note["start"], sing(note["midi"], note["end"] - note["start"]))
    backing = backing_track(music, others, melody, total, lead)
    folder.mkdir(parents=True, exist_ok=True)
    audio.save_flac(folder / "vocals.flac", np.stack([vocals, vocals]))
    audio.save_flac(folder / "backing.flac", np.stack([backing, backing]))

    notes = [{k: n[k] for k in ("start", "end", "midi", "id", "text", "inside")} for n in melody]
    contour = [None] * int(total / 0.02)
    for note in notes:
        for k in range(int(note["start"] / 0.02), min(len(contour), int(note["end"] / 0.02))):
            contour[k] = note["midi"]
    store.write_json(
        folder / "analysis.json",
        {
            "duration": round(total, 2),
            "notes": notes,
            "contour": {"hop": 0.02, "midi": contour},
            "beats": [round(b + lead, 3) for b in music["beats"]],
            "bars": [round(b + lead, 3) for b in music.get("bars", [])],
            "lines": lines_of(words_of(melody)),
            "phrases": split_phrases(notes, gap=0.35),
            "range": note_range(notes),
        },
    )
    return {
        "parts": [p["name"] for p in parts],
        "part": chosen,
        "bpm": round(bpm or music["bpm"]),
        "title": music["title"],
        "artist": music["artist"],
    }


def draw(path: Path, shift=0, small=False) -> str:
    """The whole score as one tall SVG, moved by some semitones. Small is for a phone: fewer bars a line."""
    import verovio

    with _drawing:
        # Verovio remembers where its fonts are separately for each thread.
        verovio.setDefaultResourcePath(str(Path(verovio.__file__).parent / "data"))
        return _draw(verovio.toolkit(), path, shift, small)


def _draw(toolkit, path, shift, small):
    toolkit.setOptions(
        {
            "pageWidth": 1150 if small else 2400, "pageHeight": 60000, "adjustPageHeight": True, "scale": 45,
            "breaks": "auto", "footer": "none", "header": "none", "svgViewBox": True,
            **({"transpose": str(shift)} if shift else {}),
        }
    )  # fmt: skip
    if not toolkit.loadData(ElementTree.tostring(read_xml(path), "unicode")):
        raise SheetError("This sheet music can't be drawn.")
    return toolkit.renderToSVG(1)
