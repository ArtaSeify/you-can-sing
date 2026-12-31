import base64
import hashlib
import io
import json
import subprocess
import sys
import zipfile
from types import SimpleNamespace

import pytest

from youcansing import swap, updates



@pytest.fixture(scope="module")
def key(tmp_path_factory):
    import shutil

    openssl = shutil.which("openssl") or "C:/Program Files/Git/mingw64/bin/openssl.exe"
    path = tmp_path_factory.mktemp("key") / "key.pem"
    subprocess.run([openssl, "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048", "-out", path], check=True, capture_output=True)
    shown = subprocess.run([openssl, "rsa", "-in", path, "-noout", "-modulus"], check=True, capture_output=True, text=True)

    def sign(message):
        return subprocess.run([openssl, "dgst", "-sha256", "-sign", path], input=message, check=True, capture_output=True).stdout

    return shown.stdout.strip().removeprefix("Modulus="), sign


def zipped(**files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for part in updates.PARTS:
            z.writestr(part if part == "README.md" else f"{part}/x.txt", "new")
        for name, text in files.items():
            z.writestr(name.replace("__", "/"), text)
    return out.getvalue()


@pytest.fixture
def copy(key, tmp_path, monkeypatch):
    """A copy of the app in a folder, and an update address that answers from memory."""
    public, sign = key
    (tmp_path / "youcansing").mkdir()
    (tmp_path / "youcansing" / "swap.py").write_text("")
    now = {"number": 3, "name": "1.2", "base": 1, "address": "http://updates", "key": public}
    (tmp_path / "youcansing" / "release.json").write_text(json.dumps(now))
    monkeypatch.setattr(updates.store, "ROOT", tmp_path)
    for name, path in (("WORK", ".update"), ("STARTED", ".update/started.txt"), ("RESULT", ".update/result.json")):
        monkeypatch.setattr(updates, name, tmp_path / path)
    monkeypatch.delenv("YOUCANSING_UPDATES", raising=False)
    online = {}

    def offer(data=None, sha=None, forge=False, **changes):
        data = data or zipped()
        new = {"number": 4, "name": "1.3", "base": 1, "notes": "", "page": "http://page",
               "pc": {"url": "http://updates/pc", "size": len(data), "sha256": sha or hashlib.sha256(data).hexdigest()}, **changes}  # fmt: skip
        text = json.dumps(new)
        signature = base64.b64encode(sign(text.encode())).decode()
        online["http://updates/update.json"] = json.dumps({"signed": text + (" " if forge else ""), "signature": signature}).encode()
        online["http://updates/pc"] = data

    def fetch(url, limit):
        if url not in online:
            raise OSError("away")
        return online[url]

    ran = []
    monkeypatch.setattr(updates, "fetch", fetch)
    monkeypatch.setattr(updates, "close_app", lambda: None)
    monkeypatch.setattr(updates, "subprocess", SimpleNamespace(Popen=lambda command, **_: ran.append(command), DEVNULL=None))
    offer.ran, offer.folder = ran, tmp_path
    return offer


def test_the_real_key_is_usable():
    assert int(updates.release()["key"], 16).bit_length() == 3072


def test_a_newer_version_is_offered_and_handed_over(copy):
    assert updates.status(look=True)["state"] == "problem"  # nothing there yet
    copy()
    found = updates.status(look=True)
    assert found["state"] == "available" and found["next"]["name"] == "1.3"
    updates.install()
    assert (copy.folder / ".update" / "new" / "web" / "x.txt").read_text() == "new"
    assert copy.ran[0][3:5] == ["4", "1.3"]


def test_only_newer_versions_that_fit_are_installed(copy):
    copy(number=3)
    assert updates.status(look=True)["state"] == "current"
    with pytest.raises(updates.UpdateError, match="already"):
        updates.install()
    copy(base=2)
    assert updates.status(look=True)["state"] == "full"
    with pytest.raises(updates.UpdateError, match="full download"):
        updates.install()
    assert not copy.ran


@pytest.mark.parametrize(
    "bad",
    [{"forge": True}, {"sha": "0" * 64}, {"data": zipped(**{"..__evil.txt": "x"})}, {"data": zipped(**{"data__people.json": "x"})}],
)
def test_forged_damaged_or_overreaching_updates_are_refused(copy, bad):
    copy(**bad)
    with pytest.raises(updates.UpdateError):
        updates.install()
    assert not copy.ran and not (copy.folder / "evil.txt").exists()


def test_signatures(key):
    public, sign = key
    good = sign(b"hello")
    assert updates.signed_by(public, b"hello", good)
    assert not updates.signed_by(public, b"hullo", good)
    assert not updates.signed_by(public, b"hello", good[:-1] + bytes([good[-1] ^ 1]))
    assert not updates.signed_by(public, b"hello", b"") and not updates.signed_by(updates.release()["key"], b"hello", good)


def test_swapping_puts_everything_back_if_a_file_is_in_use(tmp_path, monkeypatch):
    for name, path in (("ROOT", ""), ("WORK", ".update"), ("OLD", ".update/old"), ("NEW", ".update/new")):
        monkeypatch.setattr(swap, name, tmp_path / path)
    monkeypatch.setattr(swap.time, "sleep", lambda _: None)
    for part in ("youcansing", "web"):
        for where, text in ((tmp_path, "old"), (tmp_path / ".update" / "new", "new")):
            (where / part).mkdir(parents=True)
            (where / part / "x.txt").write_text(text)
    read = lambda: [(tmp_path / p / "x.txt").read_text() for p in ("youcansing", "web")]  # noqa: E731
    if sys.platform == "win32":
        with open(tmp_path / "web" / "x.txt"):
            with pytest.raises(OSError):
                swap.swap(["youcansing", "web"])
        assert read() == ["old", "old"]
        # Start again from a clean state.
        swap.shutil.rmtree(swap.OLD)
        swap.move(tmp_path / ".update" / "bad" / "youcansing", swap.NEW / "youcansing")
    swap.swap(["youcansing", "web"])
    assert read() == ["new", "new"]
    swap.put_back(["youcansing", "web"])
    assert read() == ["old", "old"]
