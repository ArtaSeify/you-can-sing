"""This computer's own certificate, which encrypts what phones send and receive.

No authority signs it. Phones learn its fingerprint while pairing, and from then on
talk to nothing else. It's a P-256 key and a self-signed X.509 certificate, written
out here because Python can use certificates but not make them.
"""

import base64
import hashlib
import os
import secrets
import ssl

from . import store

FILE = store.DATA / "phone-certificate.pem"

P = 2**256 - 2**224 + 2**192 + 2**96 - 1
N = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
G = (
    0x6B17D1F2E12C4247F8BCE6E563A440F277037D812DEB33A0F4A13945D898C296,
    0x4FE342E2FE1A7F9B8EE7EB4A7C0F9E162BCE33576B315ECECBB6406837BF51F5,
)
CURVE = bytes.fromhex("06082a8648ce3d030107")  # prime256v1
EC_KEY = bytes.fromhex("06072a8648ce3d0201")
ECDSA_SHA256 = bytes.fromhex("300a06082a8648ce3d040302")


def _add(a, b):
    if a is None or b is None:
        return a or b
    if a[0] == b[0]:
        if (a[1] + b[1]) % P == 0:
            return None
        slope = (3 * a[0] * a[0] - 3) * pow(2 * a[1], -1, P)
    else:
        slope = (b[1] - a[1]) * pow(b[0] - a[0], -1, P)
    x = (slope * slope - a[0] - b[0]) % P
    return x, (slope * (a[0] - x) - a[1]) % P


def _times(k, point):
    found = None
    while k:
        if k & 1:
            found = _add(found, point)
        point = _add(point, point)
        k >>= 1
    return found


def _der(tag, *parts):
    body = b"".join(parts)
    size = len(body)
    if size < 128:
        return bytes([tag, size]) + body
    length = size.to_bytes((size.bit_length() + 7) // 8, "big")
    return bytes([tag, 0x80 | len(length)]) + length + body


def _integer(value):
    return _der(0x02, value.to_bytes(value.bit_length() // 8 + 1, "big"))


def _pem(kind, data):
    text = base64.encodebytes(data).decode().replace("\n", "")
    rows = "\n".join(text[i : i + 64] for i in range(0, len(text), 64))
    return f"-----BEGIN {kind}-----\n{rows}\n-----END {kind}-----\n"


def make():
    """A new key and certificate, as PEM text."""
    private = secrets.randbelow(N - 1) + 1
    x, y = _times(private, G)
    public = _der(0x03, b"\0\4" + x.to_bytes(32, "big") + y.to_bytes(32, "big"))
    name = _der(0x30, _der(0x31, _der(0x30, bytes.fromhex("0603550403"), _der(0x0C, b"You Can Sing!"))))
    content = _der(
        0x30,
        _der(0xA0, _integer(2)),
        _integer(secrets.randbits(120) | 1),
        ECDSA_SHA256,
        name,
        # It doesn't run out: phones go by the fingerprint, and pairing again is the way to replace it.
        _der(0x30, _der(0x17, b"200101000000Z"), _der(0x18, b"21000101000000Z")),
        name,
        _der(0x30, _der(0x30, EC_KEY, CURVE), public),
    )
    hashed = int.from_bytes(hashlib.sha256(content).digest(), "big")
    r = s = 0
    while not r or not s:
        once = secrets.randbelow(N - 1) + 1
        r = _times(once, G)[0] % N
        s = pow(once, -1, N) * (hashed + r * private) % N
    signature = _der(0x03, b"\0", _der(0x30, _integer(r), _integer(s)))
    key = _der(0x30, _integer(1), _der(0x04, private.to_bytes(32, "big")), _der(0xA0, CURVE), _der(0xA1, public))
    return _pem("EC PRIVATE KEY", key) + _pem("CERTIFICATE", _der(0x30, content, ECDSA_SHA256, signature))


def path():
    """The file with the key and certificate, made the first time it's needed."""
    if not FILE.exists():
        FILE.parent.mkdir(parents=True, exist_ok=True)
        part = FILE.with_suffix(".tmp")
        part.write_text(make(), "ascii")
        os.replace(part, FILE)
    return FILE


def fingerprint():
    text = path().read_text("ascii")
    return hashlib.sha256(ssl.PEM_cert_to_DER_cert(text[text.index("-----BEGIN CERTIFICATE") :])).hexdigest()
