"""Published lyrics from LRCLIB (https://lrclib.net), a free, open lyrics database.

Only the song's title and artist are sent. A result is used only if it matches
what was heard in the recording. Singing is easy to mishear, so less has to match
when the title, artist, and length all say it's the same song.
"""

import difflib
import json
import re
import unicodedata
import urllib.parse
import urllib.request

URL = "https://lrclib.net/api/search?"
STAMP = re.compile(r"\[(\d+):(\d+(?:\.\d+)?)\]")
NOISE = re.compile(
    r"\b(official|music|lyrics?|video|audio|visuali[sz]er|hd|hq|4k|mv|m/v|live|remaster(ed)?|\d+kbps)\b", re.I
)

ENOUGH = 0.45  # share of the words heard that have to match
ENOUGH_SAME = 0.2  # the same, for timed lyrics that are listed as this very song

CREDIT = re.compile(r"(shared via|synced by|lyrics? by|subtitles? by|uploaded by)\b", re.I)  # not sung


def plain(text):
    text = unicodedata.normalize("NFKC", text.lower())
    return re.findall(r"[^\W_]+", re.sub(r"['’]", "", text))


def bare_title(title):
    """A title without "(feat. Somebody)", "Official Video", and the like."""
    title = re.sub(r"[_]+", " ", title)
    if " " not in title.strip():
        title = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", title)
    return " ".join(NOISE.sub(" ", re.sub(r"[\(\[].*?[\)\]]", " ", title)).split())


def same_song(title, artist, duration, result):
    """Whether a result has this title, artist, and length. The artist may also be part of the title."""
    ours = set(plain(f"{bare_title(title)} {artist}"))
    name = set(plain(bare_title(result.get("trackName") or "")))
    by = set(plain(result.get("artistName") or ""))
    rest = ours - name
    return (
        abs((result.get("duration") or 0) - duration) < 3
        and bool(name and rest and by)
        and name <= ours
        and (rest <= by or by <= rest)
    )


def queries(title, artist):
    """Ways to search, from file names like "AmazingGrace" or "Artist - Song (Official Video)"."""
    bare = bare_title(title)
    found = [f"{bare} {artist}".strip(), bare]
    if "-" in bare:
        found += [" ".join(bare.replace("-", " ").split())]
    return list(dict.fromkeys(q for q in found if len(q) > 1))


def ask(query):
    request = urllib.request.Request(
        URL + urllib.parse.urlencode({"q": query}), headers={"User-Agent": "sing-along app"}
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.loads(response.read(5_000_000))


def similarity(text, heard):
    """Share of the words heard that also appear, in order, in the lyrics."""
    a, b = plain(STAMP.sub(" ", text)), [w for h in heard for w in plain(h)]
    if len(a) < 10 or len(b) < 10:
        return 0.0
    same = sum(m.size for m in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks())
    return same / len(b)


def find(title, artist, duration, heard, search=ask):
    """The best matching lyrics as {text, synced: [(time, line)], title, artist, match}, or None."""
    best = None
    seen = set()
    for query in queries(title, artist):
        try:
            results = search(query)
        except (OSError, ValueError):
            continue
        near = lambda r: abs((r.get("duration") or 0) - duration)  # noqa: E731
        for r in sorted(results, key=near)[:12]:
            text = r.get("plainLyrics") or STAMP.sub("", r.get("syncedLyrics") or "")
            if r.get("id") in seen or not text:
                continue
            seen.add(r.get("id"))
            match = similarity(text, heard)
            # Lyrics timed to a recording of the same length beat equal ones without times.
            timed = bool(r.get("syncedLyrics")) and near(r) < 5
            # Words that were misheard can't say when the lines are sung, so the lyrics have to.
            same = same_song(title, artist, duration, r)
            enough = ENOUGH_SAME if timed and same else ENOUGH
            # A tidy entry beats the same words with an uploader's additions.
            rank = match + (0.05 if timed else 0) + (0.02 if same else 0) - min(near(r), 60) * 0.001
            if match >= enough and (best is None or rank > best["rank"]):
                best = {
                    "rank": rank, "match": round(match, 3), "text": text,
                    "synced": synced(r["syncedLyrics"]) if timed else [],
                    "title": r.get("trackName") or "", "artist": r.get("artistName") or "",
                }  # fmt: skip
        if best and best["match"] > 0.75:
            break
    return best


def spans(rows, length):
    """Lines from synced(), without the empty ones, and when each is sung: ([line], [(from, to)])."""
    ends = [start for start, _ in rows[1:]] + [length]
    sung = [(line, (start, max(start, end))) for (start, line), end in zip(rows, ends)
            if plain(line) and not CREDIT.match(line)]
    return [line for line, _ in sung], [span for _, span in sung]


def synced(text):
    rows = []
    for row in text.splitlines():
        for minutes, seconds in STAMP.findall(row):
            rows.append((int(minutes) * 60 + float(seconds), STAMP.sub("", row).strip()))
    return sorted(rows)
