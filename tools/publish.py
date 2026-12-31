"""Publish a new version, which every copy of the app then offers to install.

    tools/publish.py --repo owner/name           set where updates come from (once)
    tools/publish.py 1.1 --notes "What's new"    test, build, and sign version 1.1
    tools/publish.py --send                      put the built version on GitHub
    tools/publish.py --code                      prepare a copy of the code for GitHub
    tools/publish.py --code --send               put that copy on GitHub

Building changes nothing online. Look at dist/release, then send it. Copies only
accept versions signed with .tools/signing/update-key.pem: keep that file backed
up and private, along with .tools/android/signing.keystore for the phone app.

The code goes to GitHub as one commit per upload, without this repository's own
history. Everything is searched for personal details before it's sent: songs,
singers, devices, and names on this PC, and .tools/signing/private-words.txt.
"""

import argparse
import base64
import hashlib
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from singingapp import updates  # noqa: E402

RELEASE = HERE / "singingapp" / "release.json"
OUT = HERE / "dist" / "release"
SECRETS = next((p / "signing" for p in (HERE / ".tools", HERE.parent) if (p / "signing").exists()), HERE / ".tools" / "signing")
KEY = SECRETS / "update-key.pem"
PUBLIC = SECRETS.parent / "public"  # what's on GitHub, plus what's about to be
NOT_PUBLIC = (".claude/",)
TESTS = sorted(p.name for p in (HERE / "tests").glob("test_*.py"))


def tool(name, *places):
    found = shutil.which(name) or next((p for p in places if Path(p).exists()), None)
    return found or sys.exit(f"{name} wasn't found.")


def git(*arguments):
    done = subprocess.run(["git", *arguments], cwd=HERE, capture_output=True, text=True, encoding="utf-8")
    return done.stdout.strip() if done.returncode == 0 else sys.exit(done.stderr)


def write_release(**changes):
    value = {**json.loads(RELEASE.read_text("utf-8")), **changes}
    RELEASE.write_text(json.dumps(value, indent=2) + "\n", "utf-8", newline="\n")
    return value


def test():
    runs = [
        (name, subprocess.Popen([sys.executable, "-m", "pytest", "-q", f"tests/{name}"], cwd=HERE,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8"))
        for name in TESTS
    ]  # fmt: skip
    # Read them all before judging, so none is left running.
    results = [(name, run.communicate()[0], run.returncode) for name, run in runs]
    for name, text, code in results:
        if code:
            sys.exit(f"{name} failed, so nothing was built:\n{text[-3000:]}")
    print("All tests passed")


def sign(message):
    openssl = tool("openssl", "C:/Program Files/Git/mingw64/bin/openssl.exe", "C:/Program Files/Git/usr/bin/openssl.exe")
    done = subprocess.run([openssl, "dgst", "-sha256", "-sign", str(KEY)], input=message, capture_output=True)
    if done.returncode or not updates.signed_by(updates.release()["key"], message, done.stdout):
        sys.exit(f"Signing didn't work: {done.stderr.decode()}")
    return done.stdout


def package(release, notes, where, page, out=OUT, apk=None, files=None):
    """Write update.json and the files it points to. where: the address the files will be at."""
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    number = release["number"]
    pc, phone = out / f"pc-update-{number}.zip", out / "YouCanSing.apk"
    shutil.copy2(apk or HERE / "phone" / "YouCanSing.apk", phone)
    with zipfile.ZipFile(pc, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for name in files or git("ls-files", *updates.PARTS).split("\n"):
            data = (HERE / name).read_bytes()
            if name == "README.md":  # as in make_zip.py
                data = data.replace(b".venv\\Scripts\\", b"python\\")
            z.writestr(name, json.dumps(release, indent=2) if name == "singingapp/release.json" else data)

    def about(path):
        data = path.read_bytes()
        return {"url": f"{where}/{path.name}", "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}

    text = json.dumps({
        "number": number, "name": release["name"], "base": release["base"], "notes": notes, "page": page,
        "pc": about(pc), "phone": about(phone),
    }, ensure_ascii=False)  # fmt: skip
    signature = base64.b64encode(sign(text.encode())).decode()
    (out / "update.json").write_text(json.dumps({"signed": text, "signature": signature}), "utf-8")
    return out


def build(name, notes):
    address = json.loads(RELEASE.read_text("utf-8"))["address"]
    if not address:
        sys.exit("Say where updates come from first: tools/publish.py --repo owner/name")
    if git("status", "--porcelain"):
        sys.exit("Commit your changes first, so the version is made from what's saved.")
    test()
    before = json.loads(RELEASE.read_text("utf-8"))
    release = write_release(number=before["number"] + 1, name=name)
    try:
        subprocess.run([sys.executable, "phone/build.py"], cwd=HERE, check=True)
        page = address.removesuffix("/latest/download")
        package(release, notes, f"{page}/download/v{name}", page)
    except BaseException:
        git("checkout", "--", "singingapp/release.json", "phone/YouCanSing.apk")
        raise
    git("commit", "-qam", f"Version {name}")
    print(f"Version {name} is in {OUT}. Nothing is online yet; send it with: tools/publish.py --send")


def send():
    text = json.loads((OUT / "update.json").read_text("utf-8"))["signed"]
    new = json.loads(text)
    repo = new["page"].removeprefix("https://github.com/").removesuffix("/releases")
    gh = tool("gh", "C:/Program Files/GitHub CLI/gh.exe")
    files = [str(p) for p in sorted(OUT.iterdir())]
    check_private({p.name: p.read_bytes() for p in OUT.iterdir()} | {"notes": text.encode()}, repo)
    tag = f"v{new['name']}"
    # As a draft first, so copies never see a version with files still missing.
    subprocess.run([gh, "release", "create", tag, *files, "--repo", repo, "--draft",
                    "--title", f"You Can Sing! {new['name']}", "--notes", new["notes"] or "Improvements."], check=True)  # fmt: skip
    subprocess.run([gh, "release", "edit", tag, "--repo", repo, "--draft=false", "--latest"], check=True)
    os.environ.pop("SINGINGAPP_UPDATES", None)
    for _ in range(30):  # GitHub takes a minute or two to show it everywhere
        try:
            if updates.newest()["number"] == new["number"]:
                break
        except updates.UpdateError:
            pass
        time.sleep(6)
    else:
        sys.exit(f"It's sent, but the update address doesn't show it yet. Check the page: {new['page']}")
    print(f"Version {new['name']} is online: {new['page']}")


def squeeze(data):
    """Only letters and digits, so "My Song", "my_song", and "MySong" are the same."""
    return re.sub(rb"[^a-z0-9]", b"", data.lower())


def personal_words():
    """What this PC knows about its owner: songs, singers, devices, phones, names, and addresses.

    private-words.txt adds words, one a line. A line starting with - is a word to allow, because it's an everyday one.
    """
    lines = (SECRETS / "private-words.txt").read_text("utf-8").split("\n")
    allowed = {squeeze(line[1:].encode()) for line in lines if line.startswith("-")}
    words = [line for line in lines if line and not line.startswith("-")]
    words += [socket.gethostname(), os.environ.get("USERNAME", "")]
    data = next(d for d in (HERE.parents[1] / "data", HERE / "data") if (d / "people.json").exists())
    words += [p["name"] for p in json.loads((data / "people.json").read_text("utf-8"))["people"]]
    device = json.loads((data / "device.json").read_text("utf-8"))
    for name in ("delays", "output_offsets"):
        for pair in device.get(name, {}):
            words += [pair, *pair.split(" + "), *re.findall(r"\(([^()]+)\)", pair)]
    words += [p["name"] for p in device.get("sound_profiles", [])]
    for file in data.glob("phone*.json"):
        words += re.findall(r'"(?:name|id)": *"([^"]+)"', file.read_text("utf-8"))
    for file in (data / "songs").glob("*/meta.json"):
        if not file.parent.name.startswith(("starter", "scale", "free")):
            song = json.loads(file.read_text("utf-8"))
            words += [file.parent.name, song.get("title"), song.get("artist"), (song.get("details") or {}).get("album")]
    network = subprocess.run(["ipconfig", "/all"], capture_output=True, text=True, errors="replace").stdout
    words += re.findall(r"(?:IPv4|Physical|Gateway)[^:]*: ([\w.-]+)", network)
    return {w for w in (squeeze(str(word or "").encode()) for word in words) if len(w) >= 4} - allowed


def personal(name, data, words, repo):
    """Personal words in a file or its name, looking inside zips and apks too. Short ones only count as whole words."""
    if data[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            return [f for inner in z.namelist() for f in personal(f"{name}/{inner}", z.read(inner), words, repo)]
    text = (name.encode() + b"\n" + data).lower().replace(repo.lower().encode(), b"")
    whole, squeezed = set(re.findall(rb"[a-z0-9]+", text)), squeeze(text)
    return [f"{name}: {w.decode()!r}" for w in words if (w in squeezed if len(w) >= 7 else w in whole)]


def check_private(files, repo):
    words = personal_words()
    found = [f for name, data in files.items() for f in personal(name, data, words, repo)]
    if found:
        sys.exit("Personal details found, so this stops here:\n  " + "\n  ".join(found))
    print(f"No personal details in {len(files)} files ({len(words)} searched for)")


def prepare_code(message=""):
    """Copy the committed code into PUBLIC and commit it there under the GitHub name only."""
    if git("status", "--porcelain"):
        sys.exit("Commit your changes first, so the copy is made from what's saved.")
    release = json.loads(RELEASE.read_text("utf-8"))
    repo = release["address"].removeprefix("https://github.com/").removesuffix("/releases/latest/download")
    names = [n for n in git("ls-files").split("\n") if not n.startswith(NOT_PUBLIC)]
    files = {n: subprocess.run(["git", "show", f"HEAD:{n}"], cwd=HERE, capture_output=True, check=True).stdout for n in names}
    check_private(files, repo)
    gh = tool("gh", "C:/Program Files/GitHub CLI/gh.exe")
    clock = {**os.environ, "TZ": "UTC"}  # commits would show this PC's time zone
    public = lambda *a: subprocess.run(["git", *a], cwd=PUBLIC, env=clock, check=True, capture_output=True, text=True, encoding="utf-8").stdout.strip()  # noqa: E731
    user = json.loads(subprocess.run([gh, "api", "user"], check=True, capture_output=True, text=True, encoding="utf-8").stdout)
    if not PUBLIC.exists():
        subprocess.run(["git", "init", "-q", "-b", "main", str(PUBLIC)], check=True)
        public("remote", "add", "origin", f"https://github.com/{repo}.git")
    public("config", "user.name", user["login"])
    public("config", "user.email", f"{user['id']}+{user['login']}@users.noreply.github.com")
    public("config", "core.autocrlf", "false")
    public("fetch", "origin", "main")
    public("checkout", "-q", "--force", "--detach", "FETCH_HEAD")
    for name in filter(None, public("ls-files").split("\n")):
        (PUBLIC / name).unlink(missing_ok=True)
    for name, data in files.items():
        (PUBLIC / name).parent.mkdir(parents=True, exist_ok=True)
        (PUBLIC / name).write_bytes(data)
    public("add", "-A")
    if not public("status", "--porcelain"):
        sys.exit("GitHub already has this code.")
    public("commit", "-m", message or f"Code of version {release['name']}")
    print(public("show", "--stat", "--format=%an <%ae>%n%s", "HEAD"))
    print(f"Ready in {PUBLIC}. Nothing is online yet; send it with: tools/publish.py --code --send")


def main():
    ask = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ask.add_argument("name", nargs="?", help="the new version, such as 1.1")
    ask.add_argument("--notes", default="", help="what's new, shown to everyone")
    ask.add_argument("--repo", help="owner/name on GitHub")
    ask.add_argument("--send", action="store_true")
    ask.add_argument("--code", action="store_true")
    given = ask.parse_args()
    if given.repo:
        write_release(address=f"https://github.com/{given.repo}/releases/latest/download")
        print("Saved in singingapp/release.json. Commit it.")
    elif given.code and given.send:
        # In one piece, because git can't resend a piece when GitHub asks it to sign in.
        subprocess.run(["git", "-c", "http.postBuffer=100000000", "push", "origin", "HEAD:refs/heads/main"], cwd=PUBLIC, check=True)
    elif given.code:
        prepare_code(given.notes)
    elif given.send:
        send()
    elif given.name:
        build(given.name, given.notes)
    else:
        ask.print_help()


if __name__ == "__main__":
    main()
