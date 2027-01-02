# You Can Sing!

A Windows desktop app that teaches beginners to sing. It tests your vocal range, gives short
interactive lessons, and lets you sing along to your own audio files while comparing your notes
with the singer's. Free mode names the notes you sing and times how long you hold them, without a song.

There's also an [Android app](#android-app), which gets its songs from the app on your PC.

## Build it yourself

You need Windows 10 or 11 (64-bit), about 20 GB of free space, and a microphone. An NVIDIA graphics card makes preparing
songs much faster, but isn't required. Type the commands into PowerShell.

**1. Install Python 3.11 and Git.** Other Python versions may not work.

    winget install --id Python.Python.3.11
    winget install --id Git.Git

Close PowerShell and open it again, so it finds them.

**2. Get the code.**

    git clone https://github.com/ArtaSeify/you-can-sing.git
    cd you-can-sing

**3. Install what it needs.** This downloads about 3 GB, into a `.venv` folder inside this one.

    py -3.11 -m venv .venv
    .venv\Scripts\python.exe -m pip install -r requirements.txt

**4. Start it.**

    .venv\Scripts\python.exe -m youcansing

The lessons, scales, and starter songs work right away. The first time you add a song of your own, the app downloads its
AI models once (about 5 to 7 GB). Wear headphones when you sing along, so the microphone hears only you.

**5. Check that everything works** (optional, about a minute).

    .venv\Scripts\python.exe -m pytest

### If something goes wrong

- *The window never opens:* on Windows 10, install Microsoft's
  [WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/). Errors are written to `data\app.log`.
- *`py` isn't found:* open a new PowerShell window, or install Python again.
- *Installing fails on `torch`:* make sure `.venv\Scripts\python.exe --version` says 3.11.

To get newer code later, run `git pull`, then step 3's second command again.

### Build the Android app

A finished one is in `phone/YouCanSing.apk`, and the PC app offers it to your phone, so you only need this to change it.

1. Install Java 17 or newer, then open a new PowerShell window:

       winget install --id Microsoft.OpenJDK.21

2. Download Google's "Command line tools only" for Windows from the bottom of
   [this page](https://developer.android.com/studio), and unpack it anywhere.
3. In the `you-can-sing` folder, run its `sdkmanager` (put in the path you unpacked to), and accept Google's license:

       & "C:\path\to\cmdline-tools\bin\sdkmanager.bat" --sdk_root="$PWD\.tools\android" "platforms;android-36" "build-tools;36.0.0"

4. Build it:

       .venv\Scripts\python.exe phone\build.py

The first build makes your own signing key, `.tools\android\signing.keystore`. Android only installs an app over one signed
with the same key, so remove the official app from your phone first (that deletes its songs and scores), and keep the key.
For the same reason, an app you built can't install official updates.

## How a song is prepared

1. Two Mel-Band RoFormer models (`roformer.py`) separate the voices from the music, then the lead singer from the harmonies.
2. GAME (`note_model.py`) finds the notes, and SwiftF0 tracks the exact pitch used to trim them.
3. Whisper large-v3 writes down the lyrics. If published lyrics on [LRCLIB](https://lrclib.net) match what was heard
   (`lyrics.py`), they are used instead. Less has to match when the title, artist, and length all do. `align.py` then times every word
   by matching the whole text to the whole song. Published line times guide it when they suit the recording.
   Where an ad-lib covers a line that's repeated, `repeats.py` takes the tune from the other time, if it can be heard.
4. Notes come from the lead singer, so when people sing together or take turns some words can end up without any.
   `fill.py` finds those in the full vocal track instead, and removes published lines this recording doesn't have.
5. If sheet music is attached, `follow.py` lines it up with the recording, in any key or tempo.

The work happens on this computer. Only the song's title and artist are sent to LRCLIB, and Settings can turn that off.
Songs prepared by an older version can be updated from the Songs page. Songs, scores and settings are in `data/`; AI models are in `models/`.

## Singers, sheet music, and free songs

- Each singer has their own range, lessons, scores, and difficulty in `data/people/`. Songs are shared.
- `sheet.py` turns MusicXML or MIDI into a song: one part becomes the tune, the rest the backing.
- `library/` is a searchable catalogue of free songs. Its README covers sources and copyright.

## Singing together

"Sing together" on the Songs page or a song's page picks up to four profiles and a microphone for each (`group.js`). Everyone
sings the same tune, shown in the octave that suits their range, and moved if they are heard singing in another one.

- With a microphone each, everyone is scored as usual, and full runs are saved to their own history. A much quieter copy of
  another singer's note is ignored as an echo across the room.
- On a shared microphone, `voices.js` searches the sound for several pitches and `group.js` hands them out by octave, range,
  and closeness to the tune. It guesses: it can swap people, two people on the same note both get credit, and a silent
  person still collects some points. So those scores are called estimates and aren't saved.
- The octave check in `voices.js` was fitted to recordings of eight singers paired with octave-shifted copies of themselves.
  On singers left out of the fitting it was right 91 to 100% of the time for the lower voice and 85 to 95% for the upper.

## Starter songs and scales

`starter.py` plays them, so their notes are exact. The songs are written out in `starter_songs.py`: levels 1 to 3 are for
beginners, 4 to 6 are "beginner+". The scales are in `scales.py`, sung on do-re-mi so the names hold in any key.

## Android app

In Settings › Android phone, turn on "Let my phone connect" and scan the code with the phone. The page it opens installs
the app and connects it. The phone sends songs from its own storage to this PC over the home Wi-Fi, the PC prepares them,
and finished songs are kept on the phone and work anywhere. Scores and range on the phone are its own.

- `phone/`: the app, a web view around `web/` with a small Java part for files and the network. `web/js/phone.js` stands in
  for the server there, and `web/js/fit.js` repeats `fit.py` (change both together).
- `youcansing/phone.py`: what a phone may ask this PC for. It only runs while turned on, answers only private addresses,
  and needs a key the phone gets with a one-time code. Port 8747 hands out the app; songs and scores go through 8748,
  encrypted with the PC's own certificate (`certificate.py`), which the phone checks every time.
- `phone/build.py` builds `phone/YouCanSing.apk`, the file phones download. Run it after changing `web/` or `phone/`.
- A new key or speed for a song has to come from the PC once.

## Sound delay

Bluetooth headphones play sound late. The test in Settings (`delay.js`) has you tap, then clap, along to a beat. It saves
two delays per pair of headphones and microphone: when you hear a sound, and when your singing to it arrives.

Settings can also hold named sound profiles, each with its own delays, shared by every singer. Pick one there or on the sing page.
*Automatic* goes by the headphones instead.

## Sound outputs

Settings › Sound output picks what songs play through; at first that's whatever Windows uses. It can also play on others at the
same time (`outputs.js`). Each pair has its own timing, set by ear, because outputs differ in how late they play. The Android
app plays through one output only.

## Sharing the app

`.venv\Scripts\python.exe tools\make_zip.py` makes `dist\YouCanSing.zip`, which runs on another Windows PC without installing
anything. It holds no songs, scores, settings, or models; the app downloads its models when the first song is added.

## Updates

Copies on PCs and phones look for a new version when they start, unless that's switched off in Settings. They ask the address
in `youcansing/release.json`; while it's empty, updating is off. Only versions signed with `.tools/signing/update-key.pem` are
accepted. On a PC, `updates.py` downloads the new code and `swap.py` puts it in place once the app has closed. If the new
version doesn't open, the old one comes back. On a phone, `Updater.java` hands the new app to Android, which asks first. Songs,
scores, settings, and models are left alone. A folder made with `git clone` isn't updated this way; use `git pull`.

### Publishing (for the maintainer)

A fork needs its own key and address: put the public half of your key in `release.json`. To publish a version, commit your work, then:

1. `.venv\Scripts\python.exe tools\publish.py --repo owner/name`, only the first time, and commit
2. `.venv\Scripts\python.exe tools\publish.py 1.1 --notes "What's new"` tests, builds, and signs it in `dist\release`
3. `.venv\Scripts\python.exe tools\publish.py --send` puts it on GitHub
4. `.venv\Scripts\python.exe tools\publish.py --code`, then `--code --send`, puts up the code

If a version needs new Python packages, raise `base` in `release.json` and share a new zip; older copies are told to download it.

**Back up `.tools\signing\update-key.pem` and `.tools\android\signing.keystore`, and keep them private.** Without them, copies
already out there can never be updated again.

## Karaoke

*Karaoke mode* on the sing page silences the singer and hides the score. You're still scored, so turning it off shows
your score, also after the song has ended. Otherwise the score isn't saved. *Hide my notes* leaves out the line, colors, and
marks for what you sing. *Hide the notes to sing* leaves out the tune instead, and the sheet music. Once the song is over,
drag the picture to look back over it, with the notes shown again to compare. All three are remembered for each singer.

## Code

- `youcansing/`: song processing, key matching (`fit.py`), starter songs, the phone link, and the local server
- `web/`: the interface. Live pitch detection is in `pitch.js`, scoring in `score.js`, lesson text in `lessons.js`
- `tests/`: run with `.venv\Scripts\python.exe -m pytest`. `serve_test_data.py` serves the app at
  http://127.0.0.1:8738 with throwaway data

## License

The code is under the [GNU General Public License v3](LICENSE): you may use, change, and share it, and versions you share
must stay open under the same license. Two of the parts it's built on, pedalboard and mutagen, are under the GPL too.

The AI models aren't part of this repository; the app downloads them. Two of them, GAME and MMS, are for **non-commercial use
only**. The free songs have their own sources and terms, in [library/README.md](library/README.md).