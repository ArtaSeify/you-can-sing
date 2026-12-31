"""Lets a paired Android phone use this computer to prepare songs.

The app itself only listens on this computer. When the phone link is turned on, two
more servers listen on the home network. The door hands out the Android app to any
browser. Everything else goes through the encrypted one, which passes on a short list
of song requests from phones that know their key.

Browsers would warn about our own certificate, so the door can't be encrypted. The app
learns the certificate's fingerprint while pairing: both sides prove they know the code
on screen together with the fingerprint they see, so nobody in between can swap it.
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

from . import certificate, limits, qr, store

PORT = int(os.environ.get("YOUCANSING_PHONE_PORT", 8747))
SAFE_PORT = PORT + 1  # the encrypted one; the phone app counts on it being the next
# Tests listen on this computer only.
HOST = os.environ.get("YOUCANSING_PHONE_HOST", "0.0.0.0")
APK = store.ROOT / "phone" / "YouCanSing.apk"
FILE = store.DATA / "phone.json"
LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # none that look alike
CODE_LIFE = 3600
TRIES = 10  # wrong codes before a new one is made
ROUNDS = 200_000  # makes working out a code from what was sent take far longer than it lives
MAX_CONNECTIONS = 60
OLD_APP = "Update You Can Sing! on this phone first. The new version encrypts what it sends to your PC."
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
_server = {"running": [], "problem": None}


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


def own_name(host):
    """Whether an address in a browser is really this computer, not a website's name pointed at it."""
    name = (host[1:].partition("]")[0] if host.startswith("[") else host.partition(":")[0]).lower()
    return near(name) or name == "localhost" or name.partition(".")[0] == socket.gethostname().lower()


# --- What any browser on the home network can reach

door = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
    "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
}  # fmt: skip


@door.get("/")
def welcome():
    return HTMLResponse((store.ROOT / "phone" / "welcome.html").read_text("utf-8"), headers=HEADERS)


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
    """Tells a phone paired before the link was encrypted which certificate is its own computer's."""
    known = next((p for p in saved()["phones"] if p["id"] == phone), None)
    if not known or known.get("safe") or not 16 <= len(nonce) <= 128:
        raise HTTPException(404, "Not paired")
    mine = certificate.fingerprint()
    return {"certificate": mine, "proof": prove(known["key"].encode(), "hello", nonce, mine)}


class OldPairing(BaseModel):
    code: str = Field(max_length=20)


@door.post("/pair")
def pair_unsafely(request: OldPairing):
    """Older apps send the code itself, unencrypted. Someone may have seen it, so it stops working."""
    with _lock:
        if hmac.compare_digest(plain_code(request.code).encode(), code().encode()):
            _code["text"] = ""
    raise HTTPException(403, OLD_APP)


# --- What the app can reach, encrypted

safe_door = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
safe_door.get("/hosts")(hosts)


def plain_code(text):
    return re.sub(r"[^A-Z0-9]", "", text.upper())


def prove(secret, *words):
    return hmac.new(secret, " ".join(words).encode(), "sha256").hexdigest()


class Pairing(BaseModel):
    nonce: str = Field(min_length=32, max_length=128)
    proof: str = Field(max_length=64)  # that the phone knows the code, and sees our certificate
    name: str = Field(max_length=60)


@safe_door.post("/pair")
def pair(request: Pairing):
    mine = certificate.fingerprint()
    with _lock:
        secret = hashlib.pbkdf2_hmac("sha256", code().encode(), request.nonce.encode(), ROUNDS)
        if not hmac.compare_digest(request.proof.encode(), prove(secret, "phone", mine).encode()):
            _code["wrong"] += 1
            raise HTTPException(403, "That code isn't right, or it has expired. Check the code on your PC.")
        _code["text"] = ""  # each code works once
    key = secrets.token_urlsafe(32)
    phone = {
        "id": secrets.token_hex(6), "name": request.name.strip() or "Phone",
        "key": digest(key), "added": time.time(), "safe": True,
    }  # fmt: skip
    change(lambda now: {**now, "phones": [*now["phones"], phone]})
    singers = store.people()
    return {
        "id": phone["id"], "key": key, "proof": prove(secret, "pc", mine),
        "pc": socket.gethostname(), "hosts": addresses(), "port": PORT,
        "current": singers["current"],
        "people": [
            {**p, **{name: store.get(name, p["id"]) for name in ("profile", "lessons", "history")}}
            for p in singers["people"]
        ],
    }  # fmt: skip


@safe_door.post("/renew")
def renew(request: Request):
    """A new key for a phone whose old one was sent unencrypted."""
    known = phone_with(key_in(request.scope))
    if not known:
        raise HTTPException(401, "This phone isn't connected any more.")
    key = secrets.token_urlsafe(32)
    fresh = {"key": digest(key), "safe": True}
    change(lambda now: {**now, "phones": [{**p, **fresh} if p["id"] == known["id"] else p for p in now["phones"]]})
    return {"key": key}


# --- The servers on the home network


def key_in(scope):
    return Request(scope).headers.get("authorization", "").removeprefix("Bearer ")


def gate(inner=None):
    """Song requests with a phone's key go to the app itself (inner), but only encrypted; the rest to a door."""

    async def handle(scope, receive, send):
        if scope["type"] != "http":
            return

        async def refuse(status, why):
            await JSONResponse({"detail": why}, status)(scope, receive, send)

        client = (scope.get("client") or ("",))[0]
        headers = Request(scope).headers
        host, origin = headers.get("host", ""), headers.get("origin")
        if not near(client) or not own_name(host) or (origin and origin != f"{scope['scheme']}://{host}"):
            return await refuse(403, "Not allowed")
        if not inner:
            return await (refuse(403, OLD_APP) if scope["path"].startswith("/api/") else door(scope, receive, send))
        if not scope["path"].startswith("/api/"):
            return await safe_door(scope, receive, send)
        phone = await asyncio.to_thread(phone_with, key_in(scope))
        if not phone:
            return await refuse(401, "This phone isn't connected any more.")
        if not phone.get("safe"):
            return await refuse(403, OLD_APP)
        if not any(scope["method"] == m and re.fullmatch(p, scope["path"]) for m, p in ALLOWED):
            return await refuse(403, "Not allowed")
        kept = [(k, v) for k, v in scope["headers"] if k not in (b"host", b"origin", b"authorization")]
        await inner({**scope, "scheme": "http", "headers": [*kept, (b"host", b"127.0.0.1")]}, receive, send)

    return limits.Limit(handle)


def listen(port):
    listener = socket.socket()
    try:
        if os.name == "nt":  # or another program could share the port unnoticed
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        listener.bind((HOST, port))
    except OSError:
        listener.close()
        raise ValueError(f"Another program is using port {port}, so phones can't connect.") from None
    return listener


def start(inner):
    """Listen on the home network. Problems are kept for the settings page."""
    import uvicorn

    with _lock:
        if _server["running"]:
            return
        _server["problem"] = None
        listeners = []
        try:
            for port in (PORT, SAFE_PORT):
                listeners.append(listen(port))
        except ValueError as error:
            for listener in listeners:
                listener.close()
            _server["problem"] = str(error)
            return
        file = str(certificate.path())
        common = {"log_level": "warning", "lifespan": "off", "server_header": False, "limit_concurrency": MAX_CONNECTIONS}
        for listener, config in zip(listeners, (
            uvicorn.Config(gate(), **common),
            uvicorn.Config(gate(inner), ssl_certfile=file, ssl_keyfile=file, **common),
        )):  # fmt: skip
            server = uvicorn.Server(config)
            thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
            _server["running"].append((server, thread))
            thread.start()


def stop():
    with _lock:
        running, _server["running"] = _server["running"], []
    for server, _ in running:
        server.should_exit = True
        server.force_exit = True
    for _, thread in running:
        thread.join(5)


def status():
    now = saved()
    result = {
        "on": now["on"], "problem": _server["problem"], "ready": APK.exists(),
        "phones": [{**{k: p[k] for k in ("id", "name", "added")}, "safe": bool(p.get("safe"))} for p in now["phones"]],
    }  # fmt: skip
    if now["on"] and not _server["problem"]:
        address = addresses()[0]
        text = f"http://{address}:{PORT}/#{code()}"
        result.update(address=f"{address}:{PORT}", code=code(), link=text, picture=qr.svg(text))
    return result
