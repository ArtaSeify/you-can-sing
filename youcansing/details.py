"""Everything an audio file says about itself: names, album, cover, lyrics, and so on."""

import difflib
import re
from pathlib import Path

# What we call it, how to label it, and the names used by MP3, MP4, and FLAC/Ogg files.
FIELDS = [
    ("title", ("TIT2", "\xa9nam", "title")),
    ("artist", ("TPE1", "\xa9ART", "artist")),
    ("album", ("TALB", "\xa9alb", "album")),
    ("album_artist", ("TPE2", "aART", "albumartist", "album artist")),
    ("year", ("TDRC", "TDOR", "TYER", "\xa9day", "date", "originaldate", "year")),
    ("genre", ("TCON", "\xa9gen", "genre")),
    ("track", ("TRCK", "trkn", "tracknumber")),
    ("disc", ("TPOS", "disk", "discnumber")),
    ("composer", ("TCOM", "\xa9wrt", "composer")),
    ("lyricist", ("TEXT", "lyricist")),
    ("conductor", ("TPE3", "conductor")),
    ("label", ("TPUB", "label", "publisher", "organization")),
    ("bpm", ("TBPM", "tmpo", "bpm")),
    ("key", ("TKEY", "initialkey", "key")),
    ("language", ("TLAN", "language")),
    ("copyright", ("TCOP", "cprt", "copyright")),
    ("isrc", ("TSRC", "isrc")),
    ("comment", ("COMM", "\xa9cmt", "comment", "description")),
    ("lyrics", ("USLT", "\xa9lyr", "lyrics", "unsyncedlyrics", "syncedlyrics")),
]  # fmt: skip
# Windows Media files use their own names.
WMA = {
    "title": "Title", "artist": "Author", "album": "WM/AlbumTitle",
    "album_artist": "WM/AlbumArtist", "year": "WM/Year", "genre": "WM/Genre",
    "track": "WM/TrackNumber", "composer": "WM/Composer", "label": "WM/Publisher",
    "bpm": "WM/BeatsPerMinute", "key": "WM/InitialKey", "copyright": "Copyright",
    "comment": "Description", "lyrics": "WM/Lyrics",
}  # fmt: skip
STAMP = re.compile(r"\[(\d+):(\d+(?:[.:]\d+)?)\]")


def _text(value):
    if isinstance(value, list):
        if value and isinstance(value[0], tuple):  # MP4 track: (number, total)
            number, total = (*value[0], 0)[:2]
            return f"{number}/{total}" if total else str(number or "")
        return ", ".join(filter(None, (_text(v) for v in value)))
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace").strip()
    # MP3 genres can be stored as numbers; "genres" spells them out.
    text = getattr(value, "genres", None) or getattr(value, "text", value)
    if isinstance(text, list):
        return ", ".join(str(t).strip() for t in text if str(t).strip())
    return str(text).replace("\0", ", ").strip()


def _find(tags, names):
    lowered = {}
    for key in tags.keys():
        lowered.setdefault(str(key).lower(), key)
    for name in names:
        key = lowered.get(name.lower())
        if key is None and len(name) == 4 and name.isupper():
            # MP3 comments and lyrics are stored as "COMM:description:language".
            key = next((k for low, k in lowered.items() if low.startswith(name.lower() + ":")), None)
        if key is not None:
            text = _text(tags[key])
            if text:
                return text
    return ""


MAX_COVER = 20 * 1024 * 1024


def _picture(info):
    """Cover image bytes, if they really are a JPEG or PNG."""
    tags = info.tags or {}
    found = [p.data for p in getattr(info, "pictures", None) or []]
    for key in tags.keys():
        if str(key).startswith("APIC"):
            found.append(tags[key].data)
        elif key == "covr":
            found += [bytes(c) for c in tags[key]]
        elif str(key).lower() == "metadata_block_picture":
            import base64

            from mutagen.flac import Picture

            found += [Picture(base64.b64decode(v)).data for v in tags[key]]
    found = [d for d in found if len(d) <= MAX_COVER]
    return next((d for d in found if d[:3] == b"\xff\xd8\xff" or d[:8] == b"\x89PNG\r\n\x1a\n"), None)


def read(path: Path):
    """(details, cover bytes or None). Damaged tags give whatever could be read."""
    import mutagen

    details, cover = {}, None
    try:
        info = mutagen.File(path)
    except Exception:
        return details, cover
    if info is None:
        return details, cover
    tags = info.tags or {}
    for name, keys in FIELDS:
        try:
            text = _find(tags, (*keys, WMA[name]) if name in WMA else keys)
        except Exception:
            continue
        if text:
            details[name] = text[:20000] if name == "lyrics" else text[:300]
    if details.get("year"):
        year = re.search(r"\d{4}", details["year"])
        details["year"] = year.group() if year else details["year"]
    try:
        cover = _picture(info)
    except Exception:
        pass
    details["format"] = path.suffix[1:].upper()
    bitrate = getattr(info.info, "bitrate", 0)
    if bitrate:
        details["format"] += f", {round(bitrate / 1000)} kbps"
    return details, cover


def _plain(word):
    return re.sub(r"[^\w]", "", word.lower())


def rows(text):
    """The sung lines of some lyrics, without times and headings."""
    found = (STAMP.sub("", row).strip() for row in text.replace("\r", "\n").split("\n"))
    return [row for row in found if row and not re.fullmatch(r"\[.*\]|\(.*\)", row)]  # [Chorus] and the like


def align(text, lines):
    """Put the file's own lyrics on the times heard in the recording.

    Returns None when the two don't match well enough to trust.
    """
    heard = [w for line in lines for w in line["words"]]
    split = [row.split() for row in rows(text)]
    words = [w for row in split for w in row]
    if not heard or not words:
        return None
    a, b = [_plain(w) for w in words], [_plain(w["text"]) for w in heard]
    times = [None] * len(words)
    same = 0
    for i, j, size in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks():
        for k in range(size):
            times[i + k] = (heard[j + k]["start"], heard[j + k]["end"])
        same += size
    if same < 0.5 * min(len(words), len(heard)) or same < 0.4 * len(words):
        return None

    # Words that weren't heard share the time between their neighbours.
    known = [i for i, t in enumerate(times) if t]
    first, last = known[0], known[-1]
    for i in range(first - 1, -1, -1):
        start = max(0.0, times[i + 1][0] - 0.3)
        times[i] = (start, times[i + 1][0])
    for i in range(last + 1, len(words)):
        times[i] = (times[i - 1][1], times[i - 1][1] + 0.3)
    for i, j in zip(known, known[1:]):
        if j - i > 1:
            start, end = times[i][1], times[j][0]
            step = min(0.6, max(0.0, end - start) / (j - i - 1))
            for k in range(i + 1, j):
                times[k] = (start + step * (k - i - 1), start + step * (k - i))

    result, at = [], 0
    for row in split:
        timed = [
            {"start": round(s, 2), "end": round(e, 2), "text": w}
            for w, (s, e) in zip(row, times[at : at + len(row)])
        ]
        at += len(row)
        for k in range(0, len(timed), 12):
            part = timed[k : k + 12]
            result.append(
                {
                    "start": part[0]["start"],
                    "end": part[-1]["end"],
                    "text": " ".join(w["text"] for w in part),
                    "words": part,
                }
            )
    return result
