"""Reading, writing, and re-pitching audio."""

import os
import subprocess
import threading
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import soundfile as sf

RATE = 44100
MAX_SECONDS = 15 * 60
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
# Only real recordings. Playlists and scripts could make ffmpeg open other files on this computer.
FORMATS = "aac,ac3,aiff,amr,asf,avi,caf,eac3,flac,flv,matroska,mov,mp3,mpeg,mpegts,ogg,w64,wav"

PIECE = 15 * RATE  # songs are re-pitched in pieces of about this length, in parallel
PAD = RATE  # extra audio around each piece so its edges are clean
FADE = 0.04  # seconds of blending where pieces meet

_pool = ThreadPoolExecutor(os.cpu_count() or 4)
_render_locks = defaultdict(threading.Lock)


def decode(path: Path) -> np.ndarray:
    """Any audio (or video) file to float32 stereo at 44.1 kHz, shape (2, n)."""
    import imageio_ffmpeg

    command = [
        imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-nostdin",
        "-protocol_whitelist", "file,pipe", "-format_whitelist", FORMATS, "-i", str(path), "-vn",
        "-t", str(MAX_SECONDS), "-f", "f32le", "-ac", "2", "-ar", str(RATE), "pipe:1",
    ]  # fmt: skip
    result = subprocess.run(command, capture_output=True, creationflags=NO_WINDOW, timeout=1200)
    samples = np.frombuffer(result.stdout, dtype=np.float32)
    if len(samples) < RATE * 2:
        raise ValueError("This file has no readable audio, or it's shorter than a second.")
    return samples.reshape(-1, 2).T.copy()


def save_flac(path: Path, samples: np.ndarray) -> None:
    peak = float(np.abs(samples).max(initial=0))
    if peak > 0.99:
        samples = samples * (0.99 / peak)
    tmp = path.with_suffix(".tmp")
    sf.write(tmp, samples.T, RATE, format="FLAC", subtype="PCM_16")
    tmp.replace(path)


def _cut_points(samples):
    """Where to split: the quietest moment near every PIECE samples."""
    total = samples.shape[1]
    cuts = [0]
    window = int(RATE * FADE)
    while total - cuts[-1] > PIECE * 1.6:
        start = cuts[-1] + int(PIECE * 0.7)
        power = (samples[:, start : cuts[-1] + int(PIECE * 1.3)] ** 2).sum(0)
        loudness = np.convolve(power, np.ones(window), "valid")
        cuts.append(start + int(np.argmin(loudness)) + window // 2)
    return [*cuts, total]


def _best_lag(before, after, reach):
    """How far to slide `after` (within reach) so its waveform lines up with `before`."""
    size = after.shape[1] - 2 * reach
    a = before.mean(0)[reach : reach + size]
    b = after.mean(0)
    match = np.correlate(b, a, "valid")
    energy = np.convolve(b**2, np.ones(size), "valid")
    return int(np.argmax(match / np.sqrt(energy + 1e-9))) - reach


def change(samples, shift, speed, keep_voice):
    """Move the pitch by semitones and/or change the speed, shape (channels, n)."""
    from pedalboard import time_stretch

    cuts = _cut_points(samples)

    def work(k):
        first = max(0, cuts[k] - PAD)
        last = min(samples.shape[1], cuts[k + 1] + PAD)
        out = time_stretch(
            samples[:, first:last].copy(),
            RATE,
            stretch_factor=speed,
            pitch_shift_in_semitones=shift,
            # Keeps a shifted voice sounding like a person, not a chipmunk.
            preserve_formants=keep_voice,
        )
        return round(first / speed), out

    pieces = list(_pool.map(work, range(len(cuts) - 1)))
    result = np.zeros((samples.shape[0], round(samples.shape[1] / speed)), dtype=np.float32)
    half = int(RATE * FADE / 2)
    reach = int(RATE * 0.008)
    ramp = np.linspace(0, 1, 2 * half, dtype=np.float32)
    for k, (origin, piece) in enumerate(pieces):
        if k == 0:
            size = min(piece.shape[1], result.shape[1])
            result[:, :size] = piece[:, :size]
            continue
        join = round(cuts[k] / speed)
        a, b = join - half - reach, join + half + reach
        lag = _best_lag(result[:, a:b], piece[:, a - origin : b - origin], reach)
        a = join - half
        tail = piece[:, a - origin + lag :][:, : result.shape[1] - a]
        blend = result[:, a : a + 2 * half] * (1 - ramp) + tail[:, : 2 * half] * ramp
        result[:, a:] = 0
        result[:, a : a + tail.shape[1]] = tail
        result[:, a : a + 2 * half] = blend
    return result


def rendered(folder: Path, stem: str, shift: int, speed: float) -> Path:
    """The stem in another key and/or speed. Rendered once, then kept."""
    original = folder / f"{stem}.flac"
    if shift == 0 and speed == 1:
        return original
    target = folder / "cache" / f"{stem}_{shift:+d}_{round(speed * 100)}.flac"
    with _render_locks[target]:
        if not target.exists():
            target.parent.mkdir(exist_ok=True)
            samples, _ = sf.read(original, dtype="float32", always_2d=True)
            save_flac(target, change(samples.T, shift, speed, keep_voice=stem == "vocals"))
    return target


def smaller(path: Path, folder: Path) -> Path:
    """A compressed copy for phones, about a sixth of the size. Made once, then kept."""
    import imageio_ffmpeg

    target = folder / "cache" / f"{path.stem}.ogg"
    with _render_locks[target]:
        if not target.exists() or target.stat().st_mtime < path.stat().st_mtime:
            target.parent.mkdir(exist_ok=True)
            tmp = target.with_suffix(".tmp")
            command = [
                imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-nostdin", "-y", "-i", str(path),
                "-c:a", "libopus", "-b:a", "128k", "-f", "ogg", str(tmp),
            ]  # fmt: skip
            subprocess.run(command, check=True, creationflags=NO_WINDOW)
            tmp.replace(target)
    return target
