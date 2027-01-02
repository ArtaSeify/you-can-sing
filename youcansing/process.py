"""Turn an uploaded song into something you can sing along to.

Runs as its own process (python -m youcansing.process <song id>) so graphics
memory is freed afterwards and a crash can't take the app down.
"""

import os
import shutil
import sys
import traceback

from . import align, store

os.environ.setdefault("HF_HOME", str(store.MODELS / "huggingface"))
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

import numpy as np  # noqa: E402

from . import audio, details, fill, follow, lyrics, notes as notelib, repeats  # noqa: E402

VERSION = 5  # goes up when songs prepared by older versions are worth redoing
NOTES_VERSION = 2  # songs from this version on only need their lyrics redone
WORDS_VERSION = 5  # songs from this version on only need notes for the words that have none
CONTOUR_HOP = 0.02


class Progress:
    def __init__(self, folder):
        self.path = folder / "status.json"
        self.last = None
        self.job = (store.read_json(self.path) or {}).get("job", "all")

    def __call__(self, stage, fraction, **extra):
        value = {"state": "processing", "job": self.job, "stage": stage, "progress": round(fraction, 2), **extra}
        if value != self.last:
            store.write_json(self.path, value)
            self.last = value


def separate(mix, report):
    """Split into (all voices, the lead singer, everything else)."""
    import torch

    from . import models, roformer

    paths = [
        models.get(name, lambda f: report("Downloading listening models (first time only)", 0))
        for name in ("vocals.ckpt", "lead.ckpt")
    ]

    def run(device):
        found = mix
        for number, (path, stage) in enumerate(
            zip(paths, ("Separating the voice from the music", "Picking out the lead singer"))
        ):
            model = roformer.load(path, device)
            source = found
            found = roformer.run(model, source, lambda f: report(stage, (number + f) / 2))
            del model
            if number == 0:
                voices = found
        return voices, found

    try:
        voices, lead = run("cuda" if torch.cuda.is_available() else "cpu")
    except RuntimeError as error:  # usually out of graphics memory
        if not torch.cuda.is_available():
            raise
        print("Graphics card failed, using the processor instead:", error)
        torch.cuda.empty_cache()
        voices, lead = run("cpu")
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
    # With heavily doubled singing there may be no single lead to pick out.
    if np.sqrt(np.mean(lead**2)) < 0.4 * np.sqrt(np.mean(voices**2)):
        lead = voices
    return voices, lead, mix - voices


def to_mono_16k(samples):
    from scipy.signal import resample_poly

    return resample_poly(samples.mean(0), 160, 441).astype(np.float32)


def track_pitch(mono16k):
    """Pitch in MIDI numbers (nan where nobody sings) and the time step."""
    from swift_f0 import SwiftF0

    result = SwiftF0().detect(mono16k, 16000, fmin=65, fmax=1200)
    hop = float(result.timestamps[1] - result.timestamps[0])
    midi = notelib.hz_to_midi(np.where(result.confidence >= 0.5, result.pitch_hz, 0))

    # Separated vocals keep faint traces of the band; ignore anything very quiet.
    half = int(16000 * 0.02)
    centres = (np.asarray(result.timestamps) * 16000).astype(int)
    power = np.concatenate([[0], np.cumsum(mono16k.astype(np.float64) ** 2)])
    left = np.clip(centres - half, 0, len(mono16k) - 1)
    right = np.clip(centres + half, 1, len(mono16k))
    level = np.sqrt((power[right] - power[left]) / (right - left))
    midi[level < 0.05 * np.percentile(level, 95)] = np.nan
    return notelib.clean_contour(midi, hop), hop


def thin_contour(midi, hop, length):
    """The contour at a fixed step, rounded, with None for silence."""
    index = np.round(np.arange(0, length, CONTOUR_HOP) / hop).astype(int)
    index = index[index < len(midi)]
    return [None if np.isnan(v) else round(float(v), 2) for v in midi[index]]


def split_lines(words, longest=9, gap=0.7):
    """Words into short karaoke lines."""
    lines = []
    for word in words:
        line = lines[-1] if lines else None
        full = line and (
            len(line) >= longest
            or word["start"] - line[-1]["end"] > gap
            or (len(line) >= 4 and line[-1]["text"][-1:] in ",.?!;")
        )
        if line is None or full:
            lines.append([word])
        else:
            line.append(word)
    # Don't leave one or two words alone when they belong to the line before.
    for i in range(len(lines) - 1, 0, -1):
        before, line = lines[i - 1], lines[i]
        close = line[0]["start"] - before[-1]["end"] <= gap
        if len(line) <= 2 and close and len(before) + len(line) <= longest + 2:
            before.extend(lines.pop(i))
    return [
        {
            "start": line[0]["start"],
            "end": line[-1]["end"],
            "text": " ".join(w["text"] for w in line),
            "words": line,
        }
        for line in lines
        # Nobody sings a word in under 60 ms; that's Whisper repeating itself.
        if line[-1]["end"] - line[0]["start"] >= 0.06 * len(line)
    ]


# The exact versions tested, so a change on the download site can't reach this computer.
WHISPER_LARGE = "edaa852ec7e145841d8ffdb056a99866b5f0a478"
WHISPER_TURBO = "0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf"


def lyrics_model():
    """The best speech model this computer can run at a sensible speed."""
    import ctranslate2
    from faster_whisper import WhisperModel

    where = str(store.MODELS / "whisper")
    if ctranslate2.get_cuda_device_count():
        import torch

        if hasattr(os, "add_dll_directory"):  # CUDA libraries that come with torch
            os.add_dll_directory(os.path.join(os.path.dirname(torch.__file__), "lib"))
        try:
            return WhisperModel("large-v3", device="cuda", compute_type="float16", download_root=where, revision=WHISPER_LARGE)
        except (RuntimeError, ValueError) as error:
            print("Graphics card failed, using the processor instead:", error)
    return WhisperModel(
        "large-v3-turbo", device="cpu", compute_type="int8", cpu_threads=8, download_root=where,
        revision=WHISPER_TURBO,
    )


def transcribe(model, mono16k, notes, report):
    """Every word heard, with times, and the language."""
    segments, info = model.transcribe(
        mono16k,
        word_timestamps=True,
        condition_on_previous_text=False,
        # The usual speech filter throws singing away, so only skip real silence.
        vad_filter=True,
        vad_parameters={"threshold": 0.1, "min_silence_duration_ms": 3000, "speech_pad_ms": 1000},
    )
    words = []
    for segment in segments:
        report(min(1, segment.end / info.duration))
        # Whisper invents text over silence; keep only lines somebody sings.
        if not any(n["start"] < segment.end and n["end"] > segment.start for n in notes):
            continue
        for word in segment.words or []:
            if word.word.strip():
                words.append(
                    {
                        "start": round(word.start, 2),
                        "end": round(word.end, 2),
                        "text": word.word.strip(),
                    }
                )
    return words, info.language


def split_row(words, longest=12):
    """A long line in parts that read well: cut near the middle, but rather at a comma or bracket."""
    if len(words) <= longest:
        return [words]

    def cost(k):
        before, after = words[k - 1]["text"], words[k]["text"]
        good = 3 if before[-1] in ").?!" or after[0] == "(" else 2 if before[-1] in ",;:" else 0
        return abs(k - len(words) / 2) - good

    cut = min(range(3, len(words) - 2), key=cost)
    return split_row(words[:cut], longest) + split_row(words[cut:], longest)


def time_words(mono16k, rows, heard, report=lambda fraction: None, spans=None):
    """Karaoke lines for known text, timed to the singing.

    rows: [text]. heard: roughly timed words. spans: when each row is sung, if that's known better. Returns None for writing systems
    the aligner can't spell.
    """
    rows = [row.split() for row in rows]
    if spans:
        spans = [span for span, words in zip(spans, rows) if words]
    rows = [words for words in rows if words]
    every = [w for words in rows for w in words]
    if not every or sum(not align.spell(w) for w in every) > 0.2 * len(every):
        return None
    placed = align.place(align.listen(mono16k, report), rows, heard, spans)
    lines = []
    for words, times in zip(rows, placed):
        timed = [
            {"start": round(start, 2), "end": round(max(end, start + 0.05), 2), "text": text}
            for text, (start, end, _) in zip(words, times)
        ]
        for part in split_row(timed):
            # A line squeezed into no time at all isn't sung in this recording.
            if part[-1]["end"] - part[0]["start"] < 0.07 * len(part):
                continue
            lines.append(
                {
                    "start": part[0]["start"],
                    "end": part[-1]["end"],
                    "text": " ".join(w["text"] for w in part),
                    "words": part,
                }
            )
    return lines


def write_lyrics(mono, notes, meta, length, look_up, report, corrected=None):
    """(lines, where they came from). Published words beat misheard ones.

    corrected: lines the user fixed by hand; they only get new times.
    """
    words, _ = transcribe(lyrics_model(), mono, notes, lambda f: report(0.8 * f))
    lines = split_lines(words)
    known, about, spans = None, {"source": "heard"}, None
    if corrected:
        rows, about = [line["text"] for line in corrected], {"source": "edited"}
        fallback = corrected
    else:
        heard = [w["text"] for w in words]
        own = (meta.get("details") or {}).get("lyrics")
        if own and lyrics.similarity(own, heard) >= 0.45:
            known, about = lyrics.STAMP.sub("", own), {"source": "file"}
        elif look_up:
            found = lyrics.find(meta.get("title", ""), meta.get("artist", ""), length, heard)
            if found:
                known = found["text"]
                about = {"source": "lrclib", "title": found["title"], "artist": found["artist"]}
        rows = details.rows(known) if known else [line["text"] for line in lines]
        if about["source"] == "lrclib" and found["synced"]:
            sung, times = lyrics.spans(found["synced"], length)
            spans = align.fit_times([row.split() for row in sung], words, times)
            if not spans and found["match"] < lyrics.ENOUGH:
                spans = times  # too little was heard to check them
            rows = sung if spans else rows
        fallback = (details.align(known, lines) if known else None) or lines
    if fallback is lines and known:
        without = {"source": "heard"}
    else:
        without = about
    try:
        timed = time_words(mono, rows, words, lambda f: report(0.8 + 0.2 * f), spans)
        if timed:
            return timed, about
    except Exception:
        traceback.print_exc()
    return fallback, without


def process(song_id):
    folder = store.song_dir(song_id)
    report = Progress(folder)
    source = next(folder.glob("source.*"))
    meta = store.read_json(folder / "meta.json") or {}
    before = store.read_json(folder / "analysis.json") or {}

    report("Reading the file", 0)
    mix = audio.decode(source)
    length = mix.shape[1] / audio.RATE

    vocals, lead, backing = separate(mix, lambda stage, f: report(stage, 0.03 + 0.4 * f))
    audio.save_flac(folder / "vocals.flac", vocals)
    audio.save_flac(folder / "backing.flac", backing)
    shutil.rmtree(folder / "cache", ignore_errors=True)

    report("Finding the notes the singer hits", 0.45)
    midi, hop = track_pitch(to_mono_16k(lead))
    found = find_notes(
        lead.mean(0), midi, hop, lambda f: report("Finding the notes the singer hits", 0.45 + 0.2 * f)
    )
    if not found:
        raise ValueError("No singing was found in this song.")

    warning = None
    corrected = before.get("lines") if meta.get("lyrics_edited") else None
    report("Writing down the lyrics", 0.65)
    try:
        lines, about = write_lyrics(
            to_mono_16k(vocals), found, meta, length, store.lyrics_lookup(),
            lambda f: report("Writing down the lyrics", 0.65 + 0.33 * f), corrected,
        )  # fmt: skip
    except Exception:
        traceback.print_exc()
        lines, about = corrected or [], {"source": "edited" if corrected else "none"}
        if not corrected:
            warning = "The lyrics couldn't be written down, but you can still sing along."

    analysis = {
        "version": VERSION,
        "duration": round(length, 2),
        "notes": found,
        "contour": {"hop": CONTOUR_HOP, "midi": thin_contour(midi, hop, length)},
        "lines": lines,
        "lyrics": about,
        "phrases": notelib.split_phrases(found),
        "range": notelib.note_range(found),
    }
    analysis = repeats.repair(analysis, vocals)
    analysis = fill.fill(analysis, vocals, lambda f: report("Filling in missed notes", 0.98))
    follow.save(folder, analysis)
    store.write_json(folder / "status.json", {"state": "ready", "warning": warning})


def find_notes(lead, midi, hop, report):
    """Notes from the trained model, tidied with the measured pitch."""
    return notelib.fit_to_contour(note_finder(report).find(lead, report=report), midi, hop)


def note_finder(report=lambda fraction: None):
    from . import models, note_model

    return note_model.NoteModel(models.note_model_folder(lambda f: report(0)))


def redo_lyrics(song_id):
    """Only the words again: after the title was corrected, or to time them better."""
    folder = store.song_dir(song_id)
    report = Progress(folder)
    report("Writing down the lyrics", 0)
    shown = store.read_json(folder / "analysis.json")
    analysis = store.read_json(folder / "detected.json") or shown
    meta = store.read_json(folder / "meta.json")
    corrected = shown.get("lines") if meta.get("lyrics_edited") else None
    vocals = audio.decode(folder / "vocals.flac")
    lines, about = write_lyrics(
        to_mono_16k(vocals), analysis["notes"], meta,
        analysis["duration"], store.lyrics_lookup(), lambda f: report("Writing down the lyrics", f), corrected,
    )  # fmt: skip
    if analysis.get("version", 1) >= NOTES_VERSION:
        analysis["version"] = VERSION
    analysis = fill.fill(repeats.repair({**analysis, "lines": lines, "lyrics": about}, vocals), vocals)
    follow.save(folder, analysis)
    store.write_json(folder / "status.json", {"state": "ready"})


def fill_notes(song_id):
    """Only add notes for words that have none, to a song whose notes and lyrics are otherwise fine."""
    folder = store.song_dir(song_id)
    report = Progress(folder)
    report("Filling in missed notes", 0)
    shown = store.read_json(folder / "analysis.json")
    analysis = store.read_json(folder / "detected.json") or shown
    # Lyrics corrected by hand are only in what's shown.
    if (store.read_json(folder / "meta.json") or {}).get("lyrics_edited"):
        analysis = {**analysis, "lines": shown["lines"], "lyrics": {"source": "edited"}}
    vocals = audio.decode(folder / "vocals.flac")
    filled = fill.fill(analysis, vocals, lambda f: report("Filling in missed notes", f))
    follow.save(folder, {**filled, "version": VERSION})
    store.write_json(folder / "status.json", {"state": "ready"})


def main():
    song_id = sys.argv[1]
    try:
        if sys.argv[2:] == ["lyrics"]:
            redo_lyrics(song_id)
        elif sys.argv[2:] == ["fill"]:
            fill_notes(song_id)
        else:
            process(song_id)
    except Exception as error:
        traceback.print_exc()
        message = str(error) if isinstance(error, ValueError) else f"Something went wrong: {error}"
        store.write_json(
            store.song_dir(song_id) / "status.json", {"state": "error", "error": message}
        )
        sys.exit(1)


if __name__ == "__main__":
    main()
