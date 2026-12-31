"""Rebuild library/ from the two free collections it draws on.

    python tools/build_library.py <OpenEWLD zip from GitHub>

OpenEWLD calls everything in it public domain, but only checks one author per
song, so newer songs slip through. This keeps a song only if one of these holds:
  - it was first performed or published by LAST_YEAR (US copyright has expired)
  - it is traditional and not dated later than that
  - it has no date, but every author is known to have died by LAST_YEAR
"""

import json
import re
import sqlite3
import sys
import tempfile
import urllib.parse
import urllib.request
import zipfile
from collections import Counter
from pathlib import Path

root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root))

from singingapp import sheet  # noqa: E402
from singingapp.notes import note_range  # noqa: E402

LAST_YEAR = 1930
LIEDER = "OpenScore/Lieder"


def get_json(url):
    with urllib.request.urlopen(url, timeout=60) as response:
        return json.load(response)


def year_of(date):
    found = re.match(r"\d{4}", str(date or ""))
    return int(found.group()) if found else None


def popular(archive, out, work):
    names = archive.namelist()
    top = names[0].split("/")[0] + "/"
    db_file = work / "ewld.db"
    db_file.write_bytes(archive.read(next(n for n in names if n.endswith(".db"))))
    db = sqlite3.connect(db_file)
    deaths = {str(n): year_of(d) for n, d in db.execute("select common_name, death from authors")}
    # How often a song appears on records: a fair stand-in for how well known it is.
    fame = dict(db.execute("select id, sum(occurrences) from work_genres group by id"))
    entries, skipped = {}, Counter()
    for work_id, title, date, file in db.execute(
        "select id, title, first_performance_date, path_leadsheet from works"
    ):
        file, title, year = str(file), str(title), year_of(date)
        if top + file not in names or file in entries:
            skipped["missing or repeated"] += 1
            continue
        authors = [re.sub(r" \[\d+\]$", "", a.replace("_", " ")) for a in file.split("/")[1].split("-")]
        traditional = authors == ["[Traditional]"]
        died = [deaths.get(a) for a in authors]
        old = year is not None and year <= LAST_YEAR
        undated = year is None and (traditional or all(d and d <= LAST_YEAR for d in died))
        if not (old or undated):
            skipped["may be in copyright"] += 1
            continue
        path = work / "score.mxl"
        path.write_bytes(archive.read(top + file))
        try:
            music = sheet.load(path)
        except sheet.SheetError:
            skipped["unreadable"] += 1
            continue
        melody = sheet.one_voice(music["parts"][sheet.pick_melody(music["parts"])]["notes"])
        if len(melody) < 16:
            skipped["too short"] += 1
            continue
        pitches = Counter()
        for note in melody:
            pitches[note["midi"]] += note["end"] - note["start"]
        out.write(path, f"{work_id}.mxl")
        entries[file] = {
            "id": f"free-{work_id}",
            "kind": "popular",
            "title": title,
            "artist": "Traditional" if traditional else ", ".join(authors),
            **({"year": year} if year else {}),
            "file": f"{work_id}.mxl",
            "lyrics": len(sheet.words_of(melody)) > 10,
            "range": note_range(melody),
            "pitches": {m: round(t, 1) for m, t in sorted(pitches.items())},
            "fame": fame.get(work_id) or 0,
        }
    print("popular:", len(entries), dict(skipped))
    found = sorted(entries.values(), key=lambda e: (not e["lyrics"], -e["fame"], e["title"]))
    return [{k: v for k, v in e.items() if k != "fame"} for e in found]


def classical():
    commit = get_json(f"https://api.github.com/repos/{LIEDER}/commits/main")["sha"]
    tree = get_json(f"https://api.github.com/repos/{LIEDER}/git/trees/{commit}?recursive=1")
    entries = []
    for item in tree["tree"]:
        path = item["path"]
        if not (path.startswith("scores/") and path.endswith(".mxl")):
            continue
        _, composer, group, title, name = path.split("/")
        last, _, first = composer.replace("_", " ").partition(", ")
        title = re.sub(r"^\d+[a-z]? ", "", title.replace("_", " "))
        group = re.sub(r"^\d+ ", "", group.replace("_", " ")).strip()
        entries.append(
            {
                "id": f"classical-{Path(name).stem}",
                "kind": "classical",
                "title": f"{title} ({group})" if group else title,
                "artist": f"{first} {last}".strip(),
                "file": urllib.parse.quote(path),
            }
        )
    print("classical:", len(entries))
    entries.sort(key=lambda e: (e["artist"], e["title"]))
    return f"https://raw.githubusercontent.com/{LIEDER}/{commit}/", entries


def main():
    folder = root / "library"
    folder.mkdir(exist_ok=True)
    with (
        tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work,
        zipfile.ZipFile(sys.argv[1]) as archive,
        zipfile.ZipFile(folder / "songs.zip", "w", zipfile.ZIP_STORED) as out,
    ):
        songs = popular(archive, out, Path(work))
    base, more = classical()
    index = {"classical_base": base, "songs": [*songs, *more]}
    (folder / "index.json").write_text(json.dumps(index, ensure_ascii=False), "utf-8")


main()
