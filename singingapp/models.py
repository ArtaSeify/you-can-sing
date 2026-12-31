"""The trained models: where they come from, and downloading them the first time."""

import hashlib
import shutil
import urllib.request
import zipfile

from . import store

UVR = "https://github.com/TRvlvr/model_repo/releases/download/all_public_uvr_models/"
FILES = {
    # Voice out of a mix, by Kimberley Jensen
    "vocals.ckpt": (
        "https://huggingface.co/KimberleyJSN/melbandroformer/resolve/main/MelBandRoformer.ckpt",
        "87201f4d31afb5bc79993230fc49446918425574db48c01c405e44f365c7559e",
    ),
    # Lead singer out of all the voices, by aufr33 and viperx
    "lead.ckpt": (
        UVR + "mel_band_roformer_karaoke_aufr33_viperx_sdr_10.1956.ckpt",
        "1de20d459332fe8869aeb01327a31df0032262706e1365114e852dc271779813",
    ),
    # Words to times, Meta MMS (weights for non-commercial use, CC BY-NC 4.0)
    "align/model.pt": (
        "https://dl.fbaipublicfiles.com/mms/torchaudio/ctc_alignment_mling_uroman/model.pt",
        "20ef12963ab4924bef49ac4fc7f58ad5da2ee43b2c11bc8c853c9b90ecdbc680",
    ),
    # Singing to notes, by openvpi (weights for non-commercial use, CC BY-NC-SA 4.0)
    "game.zip": (
        "https://github.com/openvpi/GAME/releases/download/v1.0.3/GAME-1.0.3-large-onnx.zip",
        "8a5480539fe7d995800dc0efe149b83a1cd4f4e4a36aa2a1f7665f1765dcac08",
    ),
}


def get(name, report=lambda fraction: None):
    """Path of a model file, downloading and checking it if it isn't here yet."""
    path = store.MODELS / name
    if path.exists():
        return path
    url, expected = FILES[name]
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    digest = hashlib.sha256()
    try:
        with urllib.request.urlopen(url, timeout=60) as response, open(part, "wb") as out:
            size = int(response.headers.get("Content-Length") or 0)
            while chunk := response.read(1 << 20):
                out.write(chunk)
                digest.update(chunk)
                if size:
                    report(out.tell() / size)
    except OSError as error:
        raise ValueError(
            "The app needs to download its listening models once. Check your internet connection and try again."
        ) from error
    if digest.hexdigest() != expected:
        part.unlink()
        raise ValueError("A model download was damaged. Try again.")
    part.replace(path)
    return path


def note_model_folder(report=lambda fraction: None):
    folder = store.MODELS / "game"
    if not (folder / "config.json").exists():
        archive = get("game.zip", report)
        fresh = store.MODELS / "game.new"
        shutil.rmtree(fresh, ignore_errors=True)
        with zipfile.ZipFile(archive) as z:
            z.extractall(fresh)
        next(fresh.rglob("config.json")).parent.replace(folder)
        shutil.rmtree(fresh, ignore_errors=True)
        archive.unlink()
    return folder
