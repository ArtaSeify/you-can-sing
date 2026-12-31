"""Voice separation with Mel-Band RoFormer, much cleaner than Demucs.

A compact, inference-only version of the network from
https://github.com/lucidrains/BS-RoFormer (MIT), matching the published weights.
"""

import numpy as np
import torch
import torch.nn.functional as F
from torch import nn

RATE = 44100
CHUNK = 352800  # samples: 8 seconds
FFT, HOP, BANDS, DIM, DEPTH, HEADS, HEAD = 2048, 441, 60, 384, 6, 8, 64


class RMSNorm(nn.Module):
    def __init__(self, dim):
        super().__init__()
        self.scale = dim**0.5
        self.gamma = nn.Parameter(torch.ones(dim))

    def forward(self, x):
        return F.normalize(x.float(), dim=-1).to(x.dtype) * self.scale * self.gamma


class Rotary(nn.Module):
    def __init__(self):
        super().__init__()
        self.freqs = nn.Parameter(torch.zeros(HEAD // 2))

    def forward(self, x):
        steps = torch.arange(x.shape[-2], device=x.device, dtype=torch.float32)
        angle = steps[:, None] * self.freqs.float()
        cos, sin = angle.cos().to(x.dtype), angle.sin().to(x.dtype)
        a, b = x[..., ::2], x[..., 1::2]
        return torch.stack([a * cos - b * sin, b * cos + a * sin], -1).flatten(-2)


class Attention(nn.Module):
    def __init__(self):
        super().__init__()
        self.rotary_embed = Rotary()
        self.norm = RMSNorm(DIM)
        self.to_qkv = nn.Linear(DIM, HEADS * HEAD * 3, bias=False)
        self.to_gates = nn.Linear(DIM, HEADS)
        self.to_out = nn.Sequential(nn.Linear(HEADS * HEAD, DIM, bias=False))

    def forward(self, x):
        x = self.norm(x)
        q, k, v = self.to_qkv(x).unflatten(-1, (3, HEADS, HEAD)).permute(2, 0, 3, 1, 4)
        out = F.scaled_dot_product_attention(self.rotary_embed(q), self.rotary_embed(k), v)
        out = out * self.to_gates(x).sigmoid().transpose(1, 2)[..., None]
        return self.to_out(out.transpose(1, 2).flatten(-2))


class FeedForward(nn.Module):
    def __init__(self):
        super().__init__()
        self.net = nn.Sequential(
            RMSNorm(DIM), nn.Linear(DIM, DIM * 4), nn.GELU(), nn.Identity(), nn.Linear(DIM * 4, DIM)
        )

    def forward(self, x):
        return self.net(x)


class Transformer(nn.Module):
    def __init__(self):
        super().__init__()
        self.layers = nn.ModuleList([nn.ModuleList([Attention(), FeedForward()])])
        self.norm = RMSNorm(DIM)

    def forward(self, x):
        for attention, feed in self.layers:
            x = attention(x) + x
            x = feed(x) + x
        return self.norm(x)


class BandSplit(nn.Module):
    def __init__(self, sizes):
        super().__init__()
        self.sizes = sizes
        self.to_features = nn.ModuleList(nn.Sequential(RMSNorm(n), nn.Linear(n, DIM)) for n in sizes)

    def forward(self, x):
        return torch.stack([f(p) for f, p in zip(self.to_features, x.split(self.sizes, -1))], -2)


class MaskEstimator(nn.Module):
    def __init__(self, sizes):
        super().__init__()
        wide = DIM * 4
        self.to_freqs = nn.ModuleList(
            nn.Sequential(
                nn.Sequential(
                    nn.Linear(DIM, wide), nn.Tanh(), nn.Linear(wide, wide), nn.Tanh(), nn.Linear(wide, n * 2)
                ),
                nn.GLU(-1),
            )
            for n in sizes
        )

    def forward(self, x):
        return torch.cat([f(p) for f, p in zip(self.to_freqs, x.unbind(-2))], -1)


def mel_bands():
    """Which FFT bins each band covers, as librosa's default mel filters have it."""
    step, corner = 200 / 3, 1000.0
    ratio = np.log(6.4) / 27

    def to_mel(hz):
        return hz / step if hz < corner else corner / step + np.log(hz / corner) / ratio

    mels = np.linspace(0, to_mel(RATE / 2), BANDS + 2)
    knee = corner / step
    edges = np.where(mels < knee, mels * step, corner * np.exp(ratio * (mels - knee)))
    bins = np.linspace(0, RATE / 2, FFT // 2 + 1)
    covers = (bins > edges[:-2, None]) & (bins < edges[2:, None])
    covers[0, 0] = covers[-1, -1] = True
    return torch.from_numpy(covers)


class MelBandRoformer(nn.Module):
    def __init__(self):
        super().__init__()
        covers = mel_bands()
        bins = torch.arange(covers.shape[1]).expand_as(covers)[covers]
        self.register_buffer("index", (bins[:, None] * 2 + torch.arange(2)).flatten(), persistent=False)
        self.register_buffer("shared", covers.sum(0).repeat_interleave(2), persistent=False)
        self.register_buffer("window", torch.hann_window(FFT), persistent=False)
        sizes = [4 * n for n in covers.sum(1).tolist()]  # stereo, real and imaginary
        self.layers = nn.ModuleList(nn.ModuleList([Transformer(), Transformer()]) for _ in range(DEPTH))
        self.band_split = BandSplit(sizes)
        self.mask_estimators = nn.ModuleList([MaskEstimator(sizes)])

    def forward(self, audio):  # batch, 2, samples
        batch, _, length = audio.shape
        spec = torch.stft(audio.flatten(0, 1), FFT, HOP, window=self.window, return_complex=True)
        spec = spec.unflatten(0, (batch, 2)).transpose(1, 2).flatten(1, 2)  # batch, bin*2, time
        x = torch.view_as_real(spec[:, self.index]).transpose(1, 2).flatten(-2)
        with torch.autocast(audio.device.type, torch.float16, enabled=audio.device.type == "cuda"):
            x = self.band_split(x)
            frames, bands = x.shape[1:3]
            for over_time, over_bands in self.layers:
                x = over_time(x.transpose(1, 2).flatten(0, 1)).unflatten(0, (batch, bands)).transpose(1, 2)
                x = over_bands(x.flatten(0, 1)).unflatten(0, (batch, frames))
            mask = self.mask_estimators[0](x)
        mask = torch.view_as_complex(mask.float().unflatten(-1, (-1, 2)).contiguous()).transpose(1, 2)
        total = torch.zeros_like(spec).index_add_(1, self.index, mask)
        spec = spec * total / self.shared[None, :, None]
        spec = spec.unflatten(1, (-1, 2)).transpose(1, 2).flatten(0, 1)
        return torch.istft(spec, FFT, HOP, window=self.window, length=length).unflatten(0, (batch, 2))


def load(path, device):
    weights = torch.load(path, map_location="cpu", weights_only=True, mmap=True)
    model = MelBandRoformer()
    model.load_state_dict(weights.get("state_dict", weights))
    return model.eval().to(device)


@torch.inference_mode()
def run(model, mix, report=lambda fraction: None, batch=2):
    """The model's target (2, samples) out of a mix, in half-overlapping pieces."""
    device = model.window.device
    length = mix.shape[1]
    step = CHUNK // 2
    padded = np.pad(mix, ((0, 0), (step, step + (-length) % step)), mode="constant")
    starts = list(range(0, padded.shape[1] - CHUNK + 1, step))
    fade = torch.hann_window(CHUNK, periodic=True, device=device)
    out = np.zeros_like(padded, dtype=np.float32)
    for i in range(0, len(starts), batch):
        group = starts[i : i + batch]
        audio = torch.from_numpy(np.stack([padded[:, s : s + CHUNK] for s in group])).float().to(device)
        for s, piece in zip(group, (model(audio) * fade).cpu().numpy()):
            out[:, s : s + CHUNK] += piece
        report((i + len(group)) / len(starts))
    return out[:, step : step + length]
