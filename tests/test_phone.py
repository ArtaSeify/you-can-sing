import hashlib
import hmac
import http.client
import json
import os
import socket
import tempfile

os.environ.setdefault("YOUCANSING_DATA", tempfile.mkdtemp(prefix="youcansing-test-"))
with socket.socket() as probe:
    probe.bind(("127.0.0.1", 0))
    os.environ["YOUCANSING_PHONE_PORT"] = str(probe.getsockname()[1])
os.environ["YOUCANSING_PHONE_HOST"] = "127.0.0.1"  # tests never listen on the network

import pytest
from fastapi.testclient import TestClient

from youcansing import phone, qr
from youcansing.server import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c
        c.put("/api/phone", json={"on": False})


def ask(method, path, body=None, key=None):
    connection = http.client.HTTPConnection("127.0.0.1", phone.PORT, timeout=60)
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    if body is not None:
        body = json.dumps(body)
        headers["Content-Type"] = "application/json"
    connection.request(method, path, body, headers)
    response = connection.getresponse()
    data = response.read()
    connection.close()
    try:
        return response.status, json.loads(data)
    except ValueError:
        return response.status, data


@pytest.fixture(scope="module")
def paired(client):
    shown = client.put("/api/phone", json={"on": True}).json()
    assert shown["on"] and not shown["problem"]
    status, reply = ask("POST", "/pair", {"code": shown["code"].lower(), "name": "Test phone"})
    assert status == 200
    return {**reply, "code": shown["code"]}


def test_off_until_turned_on(client):
    assert client.get("/api/phone").json()["on"] is False
    with pytest.raises(OSError):
        ask("GET", "/")


def test_a_code_works_once_and_guessing_changes_it(client, paired):
    assert ask("POST", "/pair", {"code": paired["code"], "name": "Another"})[0] == 403
    before = client.get("/api/phone").json()["code"]
    for _ in range(phone.TRIES):
        assert ask("POST", "/pair", {"code": "WRONG", "name": "x"})[0] == 403
    assert client.get("/api/phone").json()["code"] != before


def test_the_phone_gets_songs_but_nothing_else(client, paired):
    key = paired["key"]
    status, songs = ask("GET", "/api/songs", key=key)
    assert status == 200 and any(s["id"] == "starter-row" for s in songs)
    assert all(len(s["changed"]) == 3 for s in songs if s["status"]["state"] == "ready")
    status, sound = ask("GET", "/api/songs/starter-row/audio/backing?shift=0&speed=1&small=true", key=key)
    assert status == 200 and sound[:4] == b"OggS"
    for method, path in [
        ("GET", "/api/state"), ("GET", "/api/phone"), ("PUT", "/api/phone"), ("DELETE", "/api/songs/starter-row"),
        ("PUT", "/api/profile"), ("GET", "/api/songs/../state"), ("GET", "/js/app.js"),
    ]:  # fmt: skip
        assert ask(method, path, {} if method == "PUT" else None, key)[0] in (403, 404), path


def test_strangers_are_turned_away(paired):
    assert ask("GET", "/api/songs")[0] == 401
    assert ask("GET", "/api/songs", key="made-up")[0] == 401


def test_the_pc_proves_itself_before_the_phone_sends_its_key(paired):
    nonce = "n" * 32
    status, reply = ask("GET", f"/hello?phone={paired['id']}&nonce={nonce}")
    shared = hashlib.sha256(paired["key"].encode()).hexdigest().encode()
    assert status == 200 and reply["proof"] == hmac.new(shared, nonce.encode(), "sha256").hexdigest()
    assert ask("GET", f"/hello?phone=nobody&nonce={nonce}")[0] == 404


def test_the_key_itself_is_not_saved(paired):
    assert paired["key"] not in phone.FILE.read_text("utf-8")


def test_a_removed_phone_is_locked_out_and_switching_off_closes_the_door(client):
    code = client.get("/api/phone").json()["code"]
    _, reply = ask("POST", "/pair", {"code": code, "name": "Old phone"})
    client.delete(f"/api/phone/{reply['id']}")
    assert ask("GET", "/api/songs", key=reply["key"])[0] == 401
    client.put("/api/phone", json={"on": False})
    with pytest.raises(OSError):
        ask("GET", "/")
    assert client.put("/api/phone", json={"on": True}).json()["problem"] is None
    assert ask("GET", "/")[0] == 200


def test_only_nearby_addresses_count():
    assert all(phone.near(a) for a in ("192.168.1.5", "10.0.2.2", "100.100.1.1", "::ffff:192.168.1.5", "127.0.0.1"))
    assert not any(phone.near(a) for a in ("8.8.8.8", "2606:4700::1111", "", "example.com"))


def test_qr_codes_have_the_right_size_and_corners():
    rows = qr.encode("http://192.168.1.20:8747/#ABCD2345")
    assert len(rows) == 29 and all(len(r) == 29 for r in rows)
    assert rows[0][:8] == [True] * 7 + [False]
    with pytest.raises(ValueError):
        qr.encode("x" * 200)
