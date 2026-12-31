"""Lets a paired Android phone use this computer to prepare songs.

The app itself only listens on this computer. When the phone link is turned on,
a second server listens on the home network. It hands out the Android app, and
passes on a short list of song requests from phones that know their key.
"""

import asyncio
import hashlib
import hmac
import ipaddress
import os
import re
import secrets
import socket
import threading
import time

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

from . import qr, store

PORT = int(os.environ.get("SINGINGAPP_PHONE_PORT", 8747))
# Tests listen on this computer only.
HOST = os.environ.get("SINGINGAPP_PHONE_HOST", "0.0.0.0")
APK = store.ROOT / "phone" / "YouCanSing.apk"
FILE = store.DATA / "phone.json"
LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # none that look alike
CODE_LIFE = 3600
TRIES = 10  # wrong codes before a new one is made
SONG = r"/api/songs/[a-z0-9-]{1,64}"
# Everything a phone may do. Songs can't be deleted from a phone.
ALLOWED = [
    ("GET", r"/api/songs"), ("POST", r"/api/songs"), ("GET", SONG), ("PATCH", SONG),
    ("GET", SONG + r"/(audio/(vocals|backing)|cover|sheet)"),
    ("POST", SONG + r"/(sheet|redo|retry)"), ("DELETE", SONG + r"/sheet"),
    ("POST", SONG + r"/sheet/[a-z0-9-]{1,64}"),
    ("GET", r"/api/library"), ("POST", r"/api/library/[a-z0-9-]{1,64}"),
]  # fmt: skip

_lock = threading.RLock()
_code = {"text": "", "made": 0.0, "wrong": 0}
_server = {"server": None, "thread": None, "problem": None}


def saved():
    return {"on": False, "phones": [], **(store.read_json(FILE) or {})}


def change(work):
    with _lock:
        value = work(saved())
        store.write_json(FILE, value)
        return value


def code():
    """The pairing code shown on screen now."""
    with _lock:
        if not _code["text"] or time.time() - _code["made"] > CODE_LIFE or _code["wrong"] >= TRIES:
            _code.update(text="".join(secrets.choice(LETTERS) for _ in range(8)), made=time.time(), wrong=0)
        return _code["text"]


def addresses():
    """This computer's addresses, the one on the home network first."""
    found = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.0.2.1", 9))  # sends nothing; it only picks a route
            found.append(probe.getsockname()[0])
        except OSError:
            pass
    try:
        found += socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        pass
    found = [a for a in dict.fromkeys(found) if near(a) and not a.startswith(("127.", "169.254."))]
    return [*found, f"{socket.gethostname()}.local"]


def near(address):
    """Whether an address is on a home network, or a private network."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return ip.is_private or ip.is_loopback or ip in ipaddress.ip_network("100.64.0.0/10")


def digest(key):
    return hashlib.sha256(key.encode()).hexdigest()


def phone_with(key):
    if not key:
        return None
    wanted = digest(key)
    return next((p for p in saved()["phones"] if hmac.compare_digest(p["key"], wanted)), None)


# --- What anybody on the home network can reach

door = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@door.get("/")
def welcome():
    return HTMLResponse((store.ROOT / "phone" / "welcome.html").read_text("utf-8"))


@door.get("/hosts")
def hosts():
    return {"hosts": addresses(), "port": PORT}


@door.get("/YouCanSing.apk")
def apk():
    if not APK.exists():
        raise HTTPException(404, "The Android app hasn't been built yet.")
    return FileResponse(APK, media_type="application/vnd.android.package-archive", filename=APK.name)


@door.get("/hello")
def hello(phone: str, nonce: str):
    """Proves to a phone that this is its own computer, before it sends its key."""
    known = next((p for p in saved()["phones"] if p["id"] == phone), None)
    if not known or not 16 <= len(nonce) <= 128:
        raise HTTPException(404, "Not paired")
    return {"proof": hmac.new(known["key"].encode(), nonce.encode(), "sha256").hexdigest()}


class Pairing(BaseModel):
    code: str = Field(max_length=20)
    name: str = Field(max_length=60)


@door.post("/pair")
def pair(request: Pairing):
    given = re.sub(r"[^A-Z0-9]", "", request.code.upper())
    with _lock:
        if not hmac.compare_digest(given, code()):
            _code["wrong"] += 1
            raise HTTPException(403, "That code isn't right, or it has expired. Check the code on your PC.")
        _code["text"] = ""  # each code works once
    key = secrets.token_urlsafe(32)
    phone = {
        "id": secrets.token_hex(6), "name": request.name.strip() or "Phone",
        "key": digest(key), "added": time.time(),
    }  # fmt: skip
    change(lambda now: {**now, "phones": [*now["phones"], phone]})
    singers = store.people()
    return {
        "id": phone["id"], "key": key, "pc": socket.gethostname(), "hosts": addresses(), "port": PORT,
        "current": singers["current"],
        "people": [
            {**p, **{name: store.get(name, p["id"]) for name in ("profile", "lessons", "history")}}
            for p in singers["people"]
        ],
    }  # fmt: skip


# --- The server on the home network


def gate(inner):
    """Song requests with a phone's key go to the app itself; the rest to the door."""

    async def handle(scope, receive, send):
        if scope["type"] != "http":
            return
        client = (scope.get("client") or ("",))[0]
        if not near(client):
            return await JSONResponse({"detail": "Not allowed"}, 403)(scope, receive, send)
        if not scope["path"].startswith("/api/"):
            return await door(scope, receive, send)
        key = Request(scope).headers.get("authorization", "").removeprefix("Bearer ")
        if not await asyncio.to_thread(phone_with, key):
            return await JSONResponse({"detail": "This phone isn't connected any more."}, 401)(scope, receive, send)
        if not any(scope["method"] == m and re.fullmatch(p, scope["path"]) for m, p in ALLOWED):
            return await JSONResponse({"detail": "Not allowed"}, 403)(scope, receive, send)
        headers = [(k, v) for k, v in scope["headers"] if k not in (b"host", b"origin", b"authorization")]
        await inner({**scope, "headers": [*headers, (b"host", b"127.0.0.1")]}, receive, send)

    return handle


def start(inner):
    """Listen on the home network. Problems are kept for the settings page."""
    import uvicorn

    with _lock:
        if _server["server"]:
            return
        _server["problem"] = None
        listener = socket.socket()
        try:
            if os.name == "nt":  # or another program could share the port unnoticed
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            listener.bind((HOST, PORT))
        except OSError:
            listener.close()
            _server["problem"] = f"Another program is using port {PORT}, so phones can't connect."
            return
        config = uvicorn.Config(gate(inner), log_level="warning", lifespan="off", server_header=False)
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        _server.update(server=server, thread=thread)
        thread.start()


def stop():
    with _lock:
        server, thread = _server["server"], _server["thread"]
        _server.update(server=None, thread=None)
    if server:
        server.should_exit = True
        server.force_exit = True
        thread.join(5)


def status():
    now = saved()
    result = {
        "on": now["on"], "problem": _server["problem"], "ready": APK.exists(),
        "phones": [{k: p[k] for k in ("id", "name", "added")} for p in now["phones"]],
    }  # fmt: skip
    if now["on"] and not _server["problem"]:
        address = addresses()[0]
        text = f"http://{address}:{PORT}/#{code()}"
        result.update(address=f"{address}:{PORT}", code=code(), link=text, picture=qr.svg(text))
    return result
