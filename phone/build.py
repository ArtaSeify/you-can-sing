"""Builds phone/YouCanSing.apk from phone/ and web/.

Needs Google's Android tools in .tools/android (platforms/android-36 and
build-tools/36.0.0) and a Java compiler, version 17 or newer. Point JAVA_HOME
at it, or let the script look for one.

--debug builds one whose pages can be inspected, next to the Android tools.
"""

import json
import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
# A working copy lives in .tools/ itself, next to the Android tools.
TOOLS = next((p for p in (ROOT / ".tools" / "android", ROOT.parent / "android") if (p / "build-tools").exists()), None)
if TOOLS is None:
    sys.exit("Google's Android tools aren't in .tools\\android. The README says how to get them.")
BIN = TOOLS / "build-tools" / "36.0.0"
JAR = TOOLS / "platforms" / "android-36" / "android.jar"
KEY = TOOLS / "signing.keystore"  # updates only install over an app signed with the same key
OUT = TOOLS / "work"
DEBUG = "--debug" in sys.argv
RESULT = TOOLS / "YouCanSing-debug.apk" if DEBUG else HERE / "YouCanSing.apk"


def java_home():
    found = [Path(os.environ["JAVA_HOME"])] if os.environ.get("JAVA_HOME") else []
    if shutil.which("javac"):
        found.append(Path(shutil.which("javac")).resolve().parent.parent)
    found += sorted(Path("C:/Program Files").glob("*/*/jbr"), reverse=True)
    for home in found:
        if (home / "bin" / "javac.exe").exists():
            return home
    sys.exit("No Java compiler found. Set JAVA_HOME to a JDK, version 17 or newer.")


def run(*command):
    subprocess.run([str(c) for c in command], check=True, env={**os.environ, "JAVA_HOME": str(JAVA)})


JAVA = java_home()
java = JAVA / "bin" / "java.exe"
shutil.rmtree(OUT, ignore_errors=True)
(OUT / "classes").mkdir(parents=True)
(OUT / "dex").mkdir()
shutil.copytree(ROOT / "web", OUT / "assets" / "web")
release = json.loads((ROOT / "youcansing" / "release.json").read_text("utf-8"))
if DEBUG and os.environ.get("YOUCANSING_UPDATES"):  # to try updating against a test address
    release.update(json.loads(os.environ.get("YOUCANSING_RELEASE", "{}")), address=os.environ["YOUCANSING_UPDATES"])
(OUT / "assets" / "release.json").write_text(json.dumps(release), "utf-8")
page = OUT / "assets" / "web" / "index.html"
page.write_text(page.read_text("utf-8").replace("<html", '<html class="phone"', 1), "utf-8")

number = int(time.time() // 60 - 29_000_000)  # goes up with every build
run(BIN / "aapt2.exe", "compile", "--dir", HERE / "res", "-o", OUT / "res.zip")
run(
    BIN / "aapt2.exe", "link", "-o", OUT / "bare.apk", "-I", JAR, "--manifest", HERE / "AndroidManifest.xml",
    "--java", OUT / "gen", "--custom-package", "local.youcansing", "-A", OUT / "assets", "--min-sdk-version", "26", "--target-sdk-version", "34",
    "--version-code", str(number), "--version-name", release["name"], OUT / "res.zip",
    *(["--debug-mode"] if DEBUG else []),
)  # fmt: skip
sources = [*(HERE / "src").rglob("*.java"), *(OUT / "gen").rglob("*.java")]
run(
    JAVA / "bin" / "javac.exe", "-nowarn", "-encoding", "utf-8", "--release", "17", "-Xlint:-options",
    "-classpath", JAR, "-d", OUT / "classes", *sources,
)  # fmt: skip
run(
    java, "-cp", BIN / "lib" / "d8.jar", "com.android.tools.r8.D8", "--release", "--min-api", "26",
    "--lib", JAR, "--output", OUT / "dex", *(OUT / "classes").rglob("*.class"),
)  # fmt: skip
with zipfile.ZipFile(OUT / "bare.apk", "a", zipfile.ZIP_DEFLATED) as package:
    package.write(OUT / "dex" / "classes.dex", "classes.dex")
run(BIN / "zipalign.exe", "-f", "4", OUT / "bare.apk", OUT / "aligned.apk")
if not KEY.exists():
    run(
        JAVA / "bin" / "keytool.exe", "-genkeypair", "-keystore", KEY, "-storepass", "singingapp", "-alias", "app",
        "-keyalg", "RSA", "-keysize", "3072", "-validity", "20000", "-dname", "CN=Singing App",
    )  # fmt: skip
run(
    java, "-jar", BIN / "lib" / "apksigner.jar", "sign", "--ks", KEY, "--ks-pass", "pass:singingapp",
    "--out", RESULT, OUT / "aligned.apk",
)  # fmt: skip
RESULT.with_suffix(".apk.idsig").unlink(missing_ok=True)
run(java, "-jar", BIN / "lib" / "apksigner.jar", "verify", RESULT)
print(f"Built {RESULT}, {RESULT.stat().st_size / 1e6:.1f} MB")
