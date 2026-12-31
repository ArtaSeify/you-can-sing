"""Find when each word of known lyrics is sung.

The whole text is matched to the whole song at once, so a wrong guess in one
place can't push other verses out of place.
"""

import re
import unicodedata

import numpy as np

from . import models

RATE = 16000
HOP = 320  # samples per step of the model
PIECE, EDGE = 24, 3  # seconds
LETTERS = "-aienoutsrmkldghybpwcvjzf'qx"
STAR = len(LETTERS)  # stands for any singing that isn't in the text
STAR_COST = -0.5
RUN, FREE, PULL, MOST = 2, 1.0, 1.0, 4.0  # how strongly heard words guide the match

HANGUL = (
    "g kk n d tt r m b pp s ss  j jj ch k t p h".split(" "),
    "a ae ya yae eo e yeo ye o wa wae oe yo u wo we wi yu eu ui i".split(" "),
    " k k k n n n t l k m l l l p l m p p t t ng t t k t p t".split(" "),
)


def spell(word):
    """The word in the model's letters; empty if it can't be written that way."""
    out = []
    for char in word:
        code = ord(char) - 0xAC00
        if 0 <= code < 11172:
            out += [HANGUL[0][code // 588], HANGUL[1][code % 588 // 28], HANGUL[2][code % 28]]
        else:
            out.append(unicodedata.normalize("NFKD", char.replace("’", "'")))
    return re.sub("[^a-z']", "", "".join(out).lower()).strip("'")


def listen(mono16k, report=lambda fraction: None):
    """Log probability of each letter at each step of the recording."""
    import torch
    import torchaudio

    path = models.get("align/model.pt")
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = torchaudio.pipelines.MMS_FA.get_model(with_star=False, dl_kwargs={"model_dir": str(path.parent)})
    model = model.to(device).eval()
    edge = EDGE * RATE
    padded = np.pad(mono16k, (edge, edge + PIECE * RATE))
    out = []
    total = -(-len(mono16k) // (PIECE * RATE))
    with torch.inference_mode():
        for i in range(total):
            piece = padded[i * PIECE * RATE :][: PIECE * RATE + 2 * edge]
            wave = torch.from_numpy(np.ascontiguousarray(piece, np.float32)).to(device)[None]
            scores = torch.log_softmax(model(wave)[0], -1)[0].float().cpu()
            skip, keep = edge // HOP, PIECE * RATE // HOP
            out.append(scores[skip : skip + keep])
            report((i + 1) / total)
    return torch.cat(out)[: len(mono16k) // HOP]


def anchors(lines, heard):
    """Rough times for words that were also heard, from runs of matching words."""
    from difflib import SequenceMatcher

    ours = [spell(w) for words in lines for w in words]
    theirs = [spell(w["text"]) for w in heard]
    times = np.full(len(ours), np.nan)
    for a, b, size in SequenceMatcher(None, ours, theirs, autojunk=False).get_matching_blocks():
        if size >= RUN:
            times[a : a + size] = [w["start"] for w in heard[b : b + size]]
    return times


def place(scores, lines, heard=()):
    """[[(start, end, confidence)] per word] per line. lines: [[word]]."""
    scores = np.asarray(scores, np.float32)
    scores = np.concatenate([scores, np.full((len(scores), 1), STAR_COST, np.float32)], 1)
    near = anchors(lines, heard) if len(heard) else None
    # Every letter, with an optional pause before and after each.
    tokens, owner, times = [0, STAR], [-1, -1], [np.nan, np.nan]
    count = 0
    for words in lines:
        for word in words:
            for letter in [LETTERS.index(c) for c in spell(word)] or [STAR]:
                tokens += [0, letter]
                owner += [-1, count]
                times += [np.nan, near[count] if near is not None else np.nan]
            count += 1
        tokens += [0, STAR]
        owner += [-1, -1]
        times += [np.nan, np.nan]
    tokens.append(0)
    owner.append(-1)
    times.append(np.nan)
    tokens, times = np.array(tokens), np.array(times, np.float32)
    # Two equal letters in a row need the pause between them.
    leap = np.zeros(len(tokens), bool)
    leap[2:] = (tokens[2:] != 0) & (tokens[2:] != tokens[:-2])

    second = HOP / RATE
    best = np.full(len(tokens), -np.inf, np.float32)
    best[:2] = scores[0, tokens[:2]]
    back = np.zeros((len(scores), len(tokens)), np.int8)
    options = np.full((3, len(tokens)), -np.inf, np.float32)
    known = np.flatnonzero(~np.isnan(times))
    for t in range(1, len(scores)):
        options[0] = best
        options[1, 1:] = best[:-1]
        options[2, 2:] = np.where(leap[2:], best[:-2], -np.inf)
        back[t] = options.argmax(0)
        best = options.max(0) + scores[t, tokens]
        if len(known):
            off = np.abs(t * second - times[known]) - FREE
            best[known] -= np.clip(off * PULL, 0, MOST)
    state = len(tokens) - 1 if best[-1] >= best[-2] else len(tokens) - 2
    first, last = np.zeros(count, int), np.zeros(count, int)
    sure = [[] for _ in range(count)]
    for t in range(len(scores) - 1, -1, -1):
        word = owner[state]
        if word >= 0:
            if not sure[word]:
                last[word] = t + 1
            first[word] = t
            sure[word].append(scores[t, tokens[state]])
        state -= int(back[t, state])
    out, k = [], 0
    for words in lines:
        out.append(
            [(first[i] * second, last[i] * second, float(np.exp(np.mean(sure[i] or [-9])))) for i in range(k, k + len(words))]
        )
        k += len(words)
    return out
