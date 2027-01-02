"""The local web server behind the window. Listens on this computer only."""

import shutil
import time
import traceback
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal, Optional
from urllib.parse import urlsplit

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import audio, details, fill, follow, jobs, library, limits, phone, sheet, starter, store, updates
from .fit import MAX_SHIFT, best_fit
from .process import NOTES_VERSION, VERSION, WORDS_VERSION

SPEEDS = (0.5, 0.75, 0.9, 1.0)
EXTENSIONS = {
    ".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".opus", ".wma", ".aiff", ".aif",
    ".mp4", ".webm", ".mkv", ".mov",
}  # fmt: skip
MAX_BYTES = limits.MAX_SONG


@asynccontextmanager
async def lifespan(_):
    store.SONGS.mkdir(parents=True, exist_ok=True)
    store.set_up_people()
    starter.build_all()
    read_missing_details()
    jobs.start()
    if phone.saved()["on"]:
        phone.start(app)
    yield
    phone.stop()
    jobs.stop()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(limits.Limit)

# Even if something harmful got into a page, it couldn't run, load anything from outside, or be framed.
SAFE = {
    "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; "
    "object-src 'none'; frame-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Cross-Origin-Opener-Policy": "same-origin",
}


@app.middleware("http")
async def only_our_own_page(request: Request, call_next):
    """Other websites open on this computer must not be able to use the app."""
    host = request.headers.get("host", "")
    if urlsplit(f"//{host}").hostname not in ("127.0.0.1", "localhost"):
        return JSONResponse({"detail": "Not allowed"}, 403)
    origin = request.headers.get("origin")
    if origin and origin != f"http://{host}":
        return JSONResponse({"detail": "Not allowed"}, 403)
    # Pictures, sounds, and links on other pages come without an origin, but browsers say where they're from.
    if request.headers.get("sec-fetch-site", "none") not in ("none", "same-origin"):
        return JSONResponse({"detail": "Not allowed"}, 403)
    response = await call_next(request)
    for name, value in SAFE.items():
        response.headers.setdefault(name, value)
    response.headers["Cache-Control"] = "no-cache"
    return response


def folder_of(song_id):
    try:
        folder = store.song_dir(song_id)
    except ValueError:
        raise HTTPException(404, "No such song") from None
    if not (folder / "meta.json").exists():
        raise HTTPException(404, "No such song")
    return folder


_analysis_cache = {}


def analysis_of(folder):
    path = folder / "analysis.json"
    try:
        stamp = path.stat().st_mtime_ns
    except FileNotFoundError:
        return None
    cached = _analysis_cache.get(folder.name)
    if not cached or cached[0] != stamp:
        cached = _analysis_cache[folder.name] = (stamp, store.read_json(path))
    return cached[1]


def outdated(analysis):
    version = analysis.get("version", 1)
    return version < WORDS_VERSION or (version < VERSION and bool(fill.missing(analysis)))


def summary(folder, profile):
    status = store.read_json(folder / "status.json") or {"state": "queued"}
    song = {**store.read_json(folder / "meta.json"), "status": status, "fit": None}
    analysis = analysis_of(folder) if status["state"] == "ready" else None
    if analysis:
        song["duration"] = analysis["duration"]
        song["range"] = analysis["range"]
        song["lyrics"] = analysis.get("lyrics")
        own = not song.get("starter") and not song.get("sheet")
        song["outdated"] = bool(own and outdated(analysis))
        song["fit"] = best_fit(analysis["notes"], profile["low"], profile["high"])
        # Phones keep copies; these tell them when a copy is out of date.
        song["changed"] = [stamp(folder / n) for n in ("analysis.json", "meta.json", "backing.flac")]
    return song


def stamp(path):
    try:
        return path.stat().st_mtime_ns // 1000
    except FileNotFoundError:
        return 0


@app.get("/api/state")
def state():
    saved = {name: store.get(name) for name in ("profile", "settings", "lessons", "history")}
    return {**saved, **who()}


def who():
    """Everyone with a profile, their ranges, and who is singing."""
    saved = store.people()
    people = []
    for person in saved["people"]:
        voice = store.get("profile", person["id"])
        people.append({**person, "low": voice["low"], "high": voice["high"]})
    return {"people": people, "current": saved["current"]}


class Person(BaseModel):
    name: str = Field(min_length=1, max_length=40)


def clean_name(person, people, own_id=None):
    name = person.name.strip()
    if not name:
        raise HTTPException(400, "Type a name first.")
    if any(p["name"].lower() == name.lower() and p["id"] != own_id for p in people):
        raise HTTPException(400, f"There's already a profile called {name}.")
    return name


def find_person(saved, person_id):
    for person in saved["people"]:
        if person["id"] == person_id:
            return person
    raise HTTPException(404, "That profile doesn't exist any more.")


@app.post("/api/people")
def add_person(person: Person):
    def change(saved):
        new = {"id": uuid.uuid4().hex[:12], "name": clean_name(person, saved["people"])}
        return {"current": new["id"], "people": [*saved["people"], new]}

    store.change_people(change)
    return state()


@app.post("/api/people/{person_id}/select")
def select_person(person_id: str):
    def change(saved):
        find_person(saved, person_id)
        return {**saved, "current": person_id}

    store.change_people(change)
    return state()


@app.patch("/api/people/{person_id}")
def rename_person(person_id: str, person: Person):
    def change(saved):
        find_person(saved, person_id)["name"] = clean_name(person, saved["people"], person_id)
        return saved

    store.change_people(change)
    return who()


@app.delete("/api/people/{person_id}")
def remove_person(person_id: str):
    def change(saved):
        person = find_person(saved, person_id)
        rest = [p for p in saved["people"] if p is not person]
        if not rest:
            raise HTTPException(400, "Keep at least one profile.")
        current = saved["current"] if saved["current"] != person_id else rest[0]["id"]
        return {"current": current, "people": rest}

    store.change_people(change)
    shutil.rmtree(store.person_dir(person_id), ignore_errors=True)
    return state()


class Profile(BaseModel):
    low: float = Field(ge=24, le=96)
    high: float = Field(ge=24, le=96)


@app.put("/api/profile")
def save_profile(profile: Profile):
    if profile.high - profile.low < 3:
        raise HTTPException(400, "The highest note must be above the lowest note.")
    return store.update("profile", lambda _: {**profile.model_dump(), "tested_at": time.time()})


class Delay(BaseModel):
    total: int = Field(ge=0, le=1000)
    output: int = Field(ge=0, le=1000)


class SoundProfile(Delay):
    id: str = Field(pattern=r"^[a-z0-9-]{1,40}$")
    name: str = Field(min_length=1, max_length=40)


@app.get("/api/update")
def update_status(look: bool = False):
    return updates.status(look)


@app.post("/api/update")
def install_update():
    try:
        updates.install()
    except updates.UpdateError as error:
        raise HTTPException(400, str(error)) from None
    return {"ok": True}


class GroupSinger(BaseModel):
    id: str = Field(pattern=r"^[a-z0-9-]{1,64}$")
    mic: str = Field("", max_length=200)


Name = Annotated[str, Field(max_length=300)]
LongName = Annotated[str, Field(max_length=3000)]  # several devices' names together
Offset = Annotated[int, Field(ge=-5000, le=5000)]


class Settings(BaseModel):
    mic_id: Optional[str] = Field(None, max_length=200)
    output_id: Optional[str] = Field(None, max_length=200)
    latency_ms: Optional[int] = Field(None, ge=0, le=600)
    delays: Optional[dict[LongName, Delay]] = Field(None, max_length=50)
    sound_profiles: Optional[list[SoundProfile]] = Field(None, max_length=30)
    sound_profile: Optional[str] = Field(None, max_length=40)
    extra_outputs: Optional[list[Name]] = Field(None, max_length=8)
    output_offsets: Optional[dict[LongName, Offset]] = Field(None, max_length=50)
    find_lyrics: Optional[bool] = None
    check_updates: Optional[bool] = None
    group: Optional[list[GroupSinger]] = Field(None, max_length=4)
    difficulty: Optional[Literal["easy", "normal", "strict"]] = None
    karaoke: Optional[bool] = None
    hide_singing: Optional[bool] = None
    hide_notes: Optional[bool] = None
    vocals_volume: Optional[float] = Field(None, ge=0, le=1)
    backing_volume: Optional[float] = Field(None, ge=0, le=1)


@app.put("/api/settings")
def save_settings(settings: Settings):
    changes = settings.model_dump(exclude_none=True)
    return store.update("settings", lambda old: {**old, **changes})


@app.post("/api/lessons/{lesson_id}")
def finish_lesson(lesson_id: str):
    if not store.ID_PATTERN.fullmatch(lesson_id):
        raise HTTPException(404, "No such lesson")
    return store.update("lessons", lambda old: {**old, lesson_id: time.time()})


class Result(BaseModel):
    song_id: str = Field(max_length=64)
    score: int = Field(ge=0, le=100)
    shift: int = Field(ge=-24, le=24)
    speed: float = Field(ge=0.1, le=4)
    difficulty: str = Field(max_length=20)
    person: Optional[str] = None  # whoever is singing now, unless they sang together


@app.post("/api/history")
def save_result(result: Result):
    folder_of(result.song_id)
    if result.person is not None:
        find_person(store.people(), result.person)
    entry = {**result.model_dump(exclude={"person"}), "at": time.time()}
    return store.update("history", lambda old: [*old, entry][-1000:], result.person)


@app.get("/api/songs")
def songs():
    profile = store.get("profile")
    found = [
        summary(folder, profile)
        for folder in store.SONGS.glob("*")
        if (folder / "meta.json").exists()
    ]
    return sorted(found, key=lambda s: (-s["created"], s.get("level", 0), s["title"].lower()))


def names(title, artist, fallback):
    """Title and artist, falling back on an "Artist - Title" file name."""
    if not title:
        left, dash, right = fallback.partition(" - ")
        title = right if dash else fallback
        artist = artist or (left if dash else "")
    return title[:200].strip() or "Untitled", artist[:200].strip()


def save_details(folder, path):
    """Read what the file says about itself. Returns the details, saving any cover."""
    found, cover = details.read(path)
    if cover:
        (folder / "cover").write_bytes(cover)
    return {**found, "cover": bool(cover)}


def read_missing_details():
    """Songs added before the app read file details get them now."""
    for folder in store.SONGS.glob("*"):
        meta = store.read_json(folder / "meta.json")
        source = next(folder.glob("source.*"), None)
        if meta and source and "details" not in meta and source.suffix in EXTENSIONS:
            store.update_meta(folder.name, details=save_details(folder, source))


def add_sheet(song_id, folder, path, fallback, **meta):
    """Turn a sheet into a song right away; unlike audio, it takes only moments."""
    try:
        info = sheet.build(folder, path)
    except sheet.SheetError as error:
        shutil.rmtree(folder, ignore_errors=True)
        raise HTTPException(400, str(error)) from None
    except Exception:
        traceback.print_exc()
        shutil.rmtree(folder, ignore_errors=True)
        raise HTTPException(400, "This sheet music couldn't be read.") from None
    title, artist = names(info.pop("title"), info.pop("artist"), fallback)
    meta = {"title": title, "artist": artist, **meta}
    store.write_json(folder / "status.json", {"state": "ready"})
    store.update_meta(song_id, id=song_id, created=time.time(), sheet=info, **meta)
    return summary(folder, store.get("profile"))


def sheet_type(name):
    """A file's extension, with advice about sheet music that can't be read."""
    extension = Path(name).suffix.lower()
    if extension in (".pdf", ".png", ".jpg", ".jpeg"):
        raise HTTPException(
            400,
            "Pictures and PDFs of sheet music can't be read. Look for a MusicXML (.mxl) or MIDI version.",
        )
    if extension in (".mscz", ".mscx"):
        raise HTTPException(400, "Open this in MuseScore, export it as MusicXML, and add that file.")
    return extension


@app.post("/api/songs")
def upload(file: UploadFile = File()):
    name = Path((file.filename or "").replace("\\", "/")).name
    extension = sheet_type(name)
    if extension not in EXTENSIONS | sheet.TYPES:
        raise HTTPException(400, f"{name or 'That file'} isn't a song or sheet music this app can read.")
    song_id = uuid.uuid4().hex[:12]
    folder = store.song_dir(song_id)
    folder.mkdir(parents=True)
    path = folder / f"source{extension}"
    size = 0
    with open(path, "wb") as out:
        while chunk := file.file.read(1 << 20):
            size += len(chunk)
            if size > MAX_BYTES:
                break
            out.write(chunk)
    if size > MAX_BYTES:
        shutil.rmtree(folder)
        raise HTTPException(400, "That file is too big (the limit is 500 MB).")
    if extension in sheet.TYPES:
        return add_sheet(song_id, folder, path, Path(name).stem)
    found = save_details(folder, path)
    title, artist = names(found.get("title", ""), found.get("artist", ""), Path(name).stem)
    store.update_meta(
        song_id, id=song_id, title=title, artist=artist, created=time.time(), details=found
    )
    jobs.add(song_id)
    return summary(folder, store.get("profile"))


@app.get("/api/songs/{song_id}")
def song(song_id: str):
    folder = folder_of(song_id)
    result = summary(folder, store.get("profile"))
    if result["status"]["state"] == "ready":
        result["analysis"] = analysis_of(folder)
    return result


class SongEdit(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=200)
    artist: Optional[str] = Field(None, max_length=200)
    album: Optional[str] = Field(None, max_length=200)
    year: Optional[str] = Field(None, max_length=20)
    genre: Optional[str] = Field(None, max_length=100)
    lyrics: Optional[list[LongName]] = Field(None, max_length=5000)
    part: Optional[int] = Field(None, ge=0)
    bpm: Optional[int] = Field(None, ge=30, le=300)


def reword(line, text):
    """Put corrected text on a line, spreading the words over the same time."""
    new, old = text.split(), line["words"]
    if not new:
        return None
    if len(new) == len(old):
        words = [{**w, "text": t} for w, t in zip(old, new)]
    else:
        step = (line["end"] - line["start"]) / len(new)
        words = [
            {
                "start": round(line["start"] + i * step, 2),
                "end": round(line["start"] + (i + 1) * step, 2),
                "text": t,
            }
            for i, t in enumerate(new)
        ]
    return {**line, "text": " ".join(new), "words": words}


@app.patch("/api/songs/{song_id}")
def edit(song_id: str, change: SongEdit):
    folder = folder_of(song_id)
    if change.lyrics is not None:
        analysis = analysis_of(folder)
        if not analysis or len(change.lyrics) != len(analysis["lines"]):
            raise HTTPException(400, "The lyrics changed while you were editing. Try again.")
        lines = [reword(line, text) for line, text in zip(analysis["lines"], change.lyrics)]
        store.write_json(
            folder / "analysis.json", {**analysis, "lines": [x for x in lines if x]}
        )
        if change.lyrics != [line["text"] for line in analysis["lines"]]:
            store.update_meta(song_id, lyrics_edited=True)
    meta = store.read_meta(song_id)
    changes = change.model_dump(exclude_none=True, include={"title", "artist"})
    extra = change.model_dump(exclude_none=True, include={"album", "year", "genre"})
    if extra:
        changes["details"] = {**(meta.get("details") or {}), **extra}
    if meta.get("sheet") and (change.part is not None or change.bpm is not None):
        old = meta["sheet"]
        part = old["part"] if change.part is None else change.part
        bpm = change.bpm or old["bpm"]
        if (part, bpm) != (old["part"], old["bpm"]):
            try:
                info = sheet.build(folder, next(folder.glob("source.*")), part, bpm)
            except sheet.SheetError as error:
                raise HTTPException(400, str(error)) from None
            shutil.rmtree(folder / "cache", ignore_errors=True)
            changes["sheet"] = {k: info[k] for k in ("parts", "part", "bpm")}
    store.update_meta(song_id, **changes)
    attached = meta.get("attached")
    if attached and change.part is not None and change.part != attached["part"]:
        line_up(song_id, folder, change.part)
    return song(song_id)


def line_up(song_id, folder, part=None):
    """Match the attached sheet to the recording and use its notes."""
    analysis = analysis_of(folder)
    meta = store.read_meta(song_id)
    base = store.read_json(folder / "detected.json")
    if base is None:
        base = analysis
        store.write_json(folder / "detected.json", base)
    if meta.get("lyrics_edited"):
        base = {**base, "lines": analysis["lines"], "lyrics": {"source": "edited"}}
    result, info = follow.apply(folder, base, part)
    if result is None:
        raise sheet.SheetError(
            "This sheet doesn't seem to match the recording. Check that it's the same song, "
            "or pick another part if it has several."
        )
    store.write_json(folder / "analysis.json", result)
    shutil.rmtree(folder / "cache" / "sheets", ignore_errors=True)
    store.update_meta(song_id, attached=info)


def recording(song_id):
    """The folder of a finished song that was made from audio."""
    folder = folder_of(song_id)
    meta = store.read_meta(song_id)
    if meta.get("starter") or meta.get("sheet"):
        raise HTTPException(400, "This song is already made from sheet music.")
    if (store.read_json(folder / "status.json") or {}).get("state") != "ready":
        raise HTTPException(409, "Wait until this song is ready.")
    return folder


def attach(song_id, extension, data):
    folder = recording(song_id)
    new = folder / f"new-sheet{extension}"
    old = next(folder.glob("sheet.*"), None)
    kept = folder / f"old-{old.name}" if old else None
    new.write_bytes(data)
    if old:
        old.replace(kept)
    path = folder / f"sheet{extension}"
    new.replace(path)
    try:
        line_up(song_id, folder)
    except Exception as error:
        path.unlink(missing_ok=True)
        if old:
            kept.replace(old)
        if isinstance(error, sheet.SheetError):
            raise HTTPException(400, str(error)) from None
        traceback.print_exc()
        raise HTTPException(400, "This sheet music couldn't be used.") from None
    if kept:
        kept.unlink(missing_ok=True)
    return song(song_id)


@app.post("/api/songs/{song_id}/sheet")
def attach_file(song_id: str, file: UploadFile = File()):
    extension = sheet_type(file.filename or "")
    if extension not in sheet.TYPES:
        raise HTTPException(400, "Pick a MusicXML (.mxl, .musicxml, .xml) or MIDI file.")
    data = file.file.read(sheet.MAX_XML + 1)
    if len(data) > sheet.MAX_XML:
        raise HTTPException(400, "That file is too big to be sheet music.")
    return attach(song_id, extension, data)


@app.post("/api/songs/{song_id}/sheet/{entry_id}")
def attach_from_library(song_id: str, entry_id: str):
    return attach(song_id, ".mxl", fetch(entry_id)[1])


@app.delete("/api/songs/{song_id}/sheet")
def detach(song_id: str):
    folder = recording(song_id)
    found = store.read_json(folder / "detected.json")
    if found:
        now = analysis_of(folder)
        if store.read_meta(song_id).get("lyrics_edited"):
            found["lines"] = now["lines"]
        store.write_json(folder / "analysis.json", found)
    for path in folder.glob("sheet.*"):
        path.unlink()
    shutil.rmtree(folder / "cache" / "sheets", ignore_errors=True)
    store.update_meta(song_id, attached=None)
    return song(song_id)


@app.post("/api/songs/{song_id}/redo")
def redo(song_id: str, job: Literal["all", "lyrics"] = "all"):
    """Prepare a song again, with newer methods or a corrected title."""
    folder = recording(song_id)
    if job == "lyrics":
        store.update_meta(song_id, lyrics_edited=False)
    elif WORDS_VERSION <= (analysis_of(folder) or {}).get("version", 1) < VERSION:
        job = "fill"  # only words without notes need attention
    elif NOTES_VERSION <= (analysis_of(folder) or {}).get("version", 1) < VERSION:
        job = "lyrics"  # the notes are fine, only the words need better timing
    elif (analysis_of(folder) or {}).get("version", 1) < NOTES_VERSION:
        # Older versions didn't note when somebody corrected the lyrics by hand,
        # but correcting them saved the file again after the song was finished.
        written, finished = (folder / n for n in ("analysis.json", "status.json"))
        if written.stat().st_mtime > finished.stat().st_mtime + 2:
            store.update_meta(song_id, lyrics_edited=True)
    jobs.add(song_id, job)
    return summary(folder, store.get("profile"))


@app.post("/api/songs/{song_id}/retry")
def retry(song_id: str):
    folder = folder_of(song_id)
    if (store.read_json(folder / "status.json") or {}).get("state") != "error":
        raise HTTPException(400, "This song doesn't need another try.")
    jobs.add(song_id)
    return summary(folder, store.get("profile"))


@app.delete("/api/songs/{song_id}")
def delete(song_id: str):
    folder = folder_of(song_id)
    if store.read_meta(song_id).get("starter"):
        raise HTTPException(400, "Starter songs can't be removed.")
    # Removing the marker first keeps a waiting job from starting.
    (folder / "meta.json").unlink()
    jobs.cancel(song_id)
    shutil.rmtree(folder, ignore_errors=True)
    _analysis_cache.pop(song_id, None)
    return {"ok": True}


@app.get("/api/songs/{song_id}/audio/{stem}")
def stem_audio(
    song_id: str, stem: Literal["vocals", "backing"], shift: int = 0, speed: float = 1.0,
    small: bool = False,
):  # fmt: skip
    folder = folder_of(song_id)
    if abs(shift) > MAX_SHIFT or speed not in SPEEDS:
        raise HTTPException(400, "That key or speed isn't available.")
    if not (folder / f"{stem}.flac").exists():
        raise HTTPException(409, "This song isn't ready yet.")
    path = audio.rendered(folder, stem, shift, speed)
    if small:
        return FileResponse(audio.smaller(path, folder), media_type="audio/ogg")
    return FileResponse(path, media_type="audio/flac")


@app.get("/api/songs/{song_id}/cover")
def cover(song_id: str):
    path = folder_of(song_id) / "cover"
    if not path.exists():
        raise HTTPException(404, "No cover")
    kind = "image/png" if path.read_bytes()[:4] == b"\x89PNG" else "image/jpeg"
    return FileResponse(path, media_type=kind)


@app.get("/api/songs/{song_id}/sheet")
def sheet_page(song_id: str, shift: int = 0, small: bool = False):
    folder = folder_of(song_id)
    attached = (store.read_meta(song_id).get("attached") or {})
    source = next(folder.glob("sheet.*" if attached else "source.*"), None)
    if source is None or source.suffix not in sheet.XML_TYPES or abs(shift) > MAX_SHIFT:
        raise HTTPException(404, "This song has no sheet music to show.")
    shift += attached.get("key", 0)  # the recording may be in another key than the sheet
    drawn = folder / "cache" / "sheets" / f"{shift:+d}{'-small' if small else ''}.svg"
    if not drawn.exists():
        try:
            picture = sheet.draw(source, shift, small)
        except sheet.SheetError as error:
            raise HTTPException(400, str(error)) from None
        drawn.parent.mkdir(parents=True, exist_ok=True)
        drawn.write_text(picture, "utf-8")
    # Drawn from somebody's file, so opened by itself it may do nothing at all.
    return FileResponse(drawn, media_type="image/svg+xml", headers={
        "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox"})


@app.get("/api/library")
def search_library(q: str = "", kind: Literal["popular", "classical"] = "popular", fits: bool = False,
                   low: Optional[float] = None, high: Optional[float] = None):  # fmt: skip
    """low and high: the range of a singer on a phone, instead of the one singing here."""
    profile = {"low": low, "high": high} if low and high else store.get("profile")
    found = []
    total = 0
    for entry in library.search(q, kind):
        fit = best_fit(library.notes_of(entry), profile["low"], profile["high"])
        if fits and (not fit or fit["better"] == "hard"):
            continue
        total += 1
        if len(found) < 60:
            shown = {k: entry[k] for k in ("id", "title", "artist", "year", "range", "lyrics") if k in entry}
            added = (store.song_dir(entry["id"]) / "meta.json").exists()
            found.append({**shown, "fit": fit, "added": added})
    return {"total": total, "songs": found}


def fetch(entry_id):
    entry = library.find(entry_id)
    if not entry:
        raise HTTPException(404, "That song isn't in the library.")
    try:
        return entry, library.fetch(entry)
    except OSError:
        raise HTTPException(
            502, "The sheet music couldn't be downloaded. Check your internet connection."
        ) from None


@app.post("/api/library/{entry_id}")
def add_from_library(entry_id: str):
    if not library.find(entry_id):
        raise HTTPException(404, "That song isn't in the library.")
    folder = store.song_dir(entry_id)
    if (folder / "meta.json").exists():
        return summary(folder, store.get("profile"))
    entry, data = fetch(entry_id)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "source.mxl"
    path.write_bytes(data)
    about = {"year": str(entry["year"])} if entry.get("year") else {}
    return add_sheet(
        entry_id, folder, path, entry["title"], title=entry["title"], artist=entry["artist"], details=about
    )


@app.get("/api/phone")
def phone_status():
    return phone.status()


class PhoneLink(BaseModel):
    on: bool


@app.put("/api/phone")
def switch_phone(link: PhoneLink):
    phone.change(lambda now: {**now, "on": link.on})
    if link.on:
        phone.start(app)
    else:
        phone.stop()
    return phone.status()


@app.delete("/api/phone/{phone_id}")
def forget_phone(phone_id: str):
    phone.change(lambda now: {**now, "phones": [p for p in now["phones"] if p["id"] != phone_id]})
    return phone.status()


app.mount("/", StaticFiles(directory=store.WEB, html=True), name="web")
