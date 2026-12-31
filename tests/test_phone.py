import hashlib
import hmac
import http.client
import json
import os
import re
import socket
import ssl
import tempfile

os.environ.setdefault("YOUCANSING_DATA", tempfile.mkdtemp(prefix="youcansing-test-"))
for _ in range(50):  # two free ports in a row
    with socket.socket() as probe, socket.socket() as after:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        try:
            after.bind(("127.0.0.1", port + 1))
        except (OSError, OverflowError):
            continue
        os.environ["YOUCANSING_PHONE_PORT"] = str(port)
        break
os.environ["YOUCANSING_PHONE_HOST"] = "127.0.0.1"  # tests never listen on the network

import pytest
from fastapi.testclient import TestClient

from youcansing import certificate, phone, qr
from youcansing.server import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app, base_url="http://127.0.0.1") as c:
        yield c
        c.put("/api/phone", json={"on": False})


def ask(method, path, body=None, key=None, safe=True, **headers):
    """One request, the way the phone sends it: only to a PC showing the right certificate."""
    if safe:
        context = ssl.create_default_context(cafile=str(certificate.path()))
        context.check_hostname = False
        connection = http.client.HTTPSConnection("127.0.0.1", phone.SAFE_PORT, timeout=60, context=context)
    else:
        connection = http.client.HTTPConnection("127.0.0.1", phone.PORT, timeout=60)
    headers = {k.replace("_", "-"): v for k, v in headers.items()}
    if key:
        headers["Authorization"] = f"Bearer {key}"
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


def pair(code, name="Test phone", seen=None):
    """What the phone does with a code. seen: the certificate it was shown."""
    nonce = os.urandom(16).hex()
    secret = hashlib.pbkdf2_hmac("sha256", code.encode(), nonce.encode(), phone.ROUNDS)
    proof = hmac.new(secret, f"phone {seen or certificate.fingerprint()}".encode(), "sha256").hexdigest()
    status, reply = ask("POST", "/pair", {"nonce": nonce, "proof": proof, "name": name})
    if status == 200:
        assert reply["proof"] == hmac.new(secret, f"pc {certificate.fingerprint()}".encode(), "sha256").hexdigest()
    return status, reply


@pytest.fixture(scope="module")
def paired(client):
    shown = client.put("/api/phone", json={"on": True}).json()
    assert shown["on"] and not shown["problem"]
    status, reply = pair(shown["code"])
    assert status == 200
    return {**reply, "code": shown["code"]}


def test_off_until_turned_on(client):
    assert client.get("/api/phone").json()["on"] is False
    with pytest.raises(OSError):
        ask("GET", "/", safe=False)


def test_a_code_works_once_and_guessing_changes_it(client, paired):
    assert pair(paired["code"], "Another")[0] == 403
    before = client.get("/api/phone").json()["code"]
    for _ in range(phone.TRIES):
        assert pair("WRONG")[0] == 403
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


def test_someone_in_between_with_another_certificate_cannot_pair(client, paired):
    code = client.get("/api/phone").json()["code"]
    assert pair(code, seen="ab" * 32)[0] == 403
    assert pair(code)[0] == 200


def test_nothing_private_goes_unencrypted(client, paired):
    status, reply = ask("GET", "/api/songs", key=paired["key"], safe=False)
    assert status == 403 and "Update" in reply["detail"]
    # An older app sends the code where others can read it, so that code is used up.
    code = client.get("/api/phone").json()["code"]
    assert ask("POST", "/pair", {"code": code, "name": "Old app"}, safe=False)[0] == 403
    assert client.get("/api/phone").json()["code"] != code


def test_a_phone_from_before_encryption_moves_over_with_a_new_key(client, paired):
    old = {"id": "0ld0ld", "name": "Old phone", "key": phone.digest("old-key"), "added": 1}
    phone.change(lambda now: {**now, "phones": [*now["phones"], old]})
    assert ask("GET", "/api/songs", key="old-key")[0] == 403
    nonce = "n" * 32
    status, reply = ask("GET", f"/hello?phone=0ld0ld&nonce={nonce}", safe=False)
    words = f"hello {nonce} {certificate.fingerprint()}"
    assert status == 200 and reply["certificate"] == certificate.fingerprint()
    assert reply["proof"] == hmac.new(phone.digest("old-key").encode(), words.encode(), "sha256").hexdigest()
    status, reply = ask("POST", "/renew", {}, key="old-key")
    assert status == 200 and ask("GET", "/api/songs", key=reply["key"])[0] == 200
    assert ask("GET", "/api/songs", key="old-key")[0] == 401
    assert ask("POST", "/renew", {}, key="old-key")[0] == 401
    assert ask("GET", f"/hello?phone=0ld0ld&nonce={nonce}", safe=False)[0] == 404
    assert ask("GET", f"/hello?phone=nobody&nonce={nonce}", safe=False)[0] == 404


def test_websites_cannot_reach_the_link(paired):
    for safe in (True, False):
        assert ask("GET", "/hosts", safe=safe)[0] == 200
        assert ask("GET", "/hosts", safe=safe, Origin="http://evil.example")[0] == 403
        assert ask("GET", "/hosts", safe=safe, Host="evil.example")[0] == 403


def test_a_stranger_cannot_fill_the_memory(paired):
    for safe in (True, False):
        assert ask("POST", "/pair", {"code": "A" * 2_000_000, "nonce": "", "proof": "", "name": ""}, safe=safe)[0] == 413


def test_the_certificate_is_sound_and_every_computer_has_its_own():
    first, second = certificate.make(), certificate.make()
    assert first != second
    for text in (first, second):
        der = ssl.PEM_cert_to_DER_cert(re.search(r"-----BEGIN CERTIFICATE.*", text, re.S).group())
        context = ssl.create_default_context(cadata=der)
        assert context.cert_store_stats()["x509"] == 1


def test_the_key_itself_is_not_saved(paired):
    assert paired["key"] not in phone.FILE.read_text("utf-8")


def test_a_removed_phone_is_locked_out_and_switching_off_closes_the_door(client):
    code = client.get("/api/phone").json()["code"]
    _, reply = pair(code, "Lost phone")
    client.delete(f"/api/phone/{reply['id']}")
    assert ask("GET", "/api/songs", key=reply["key"])[0] == 401
    client.put("/api/phone", json={"on": False})
    with pytest.raises(OSError):
        ask("GET", "/", safe=False)
    with pytest.raises(OSError):
        ask("GET", "/hosts")
    assert client.put("/api/phone", json={"on": True}).json()["problem"] is None
    assert ask("GET", "/", safe=False)[0] == 200 and ask("GET", "/hosts")[0] == 200


def test_only_nearby_addresses_count():
    assert all(phone.near(a) for a in ("192.168.1.5", "10.0.2.2", "100.100.1.1", "::ffff:192.168.1.5", "127.0.0.1"))
    assert not any(phone.near(a) for a in ("8.8.8.8", "2606:4700::1111", "", "example.com"))


def test_qr_codes_have_the_right_size_and_corners():
    rows = qr.encode("http://192.168.1.20:8747/#ABCD2345")
    assert len(rows) == 29 and all(len(r) == 29 for r in rows)
    assert rows[0][:8] == [True] * 7 + [False]
    with pytest.raises(ValueError):
        qr.encode("x" * 200)
