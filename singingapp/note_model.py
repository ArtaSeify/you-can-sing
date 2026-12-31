"""Singing to notes with GAME (https://github.com/openvpi/GAME), a trained note finder."""

import json

import numpy as np

STEPS = 8
LANGUAGES = {"en": "en", "ja": "ja", "zh": "zh", "yue": "yue"}


def pieces(mono, rate, longest=24.0, shortest=6.0):
    """Cut at the quietest moments, so no piece is too long for the model."""
    hop = rate // 50
    frames = len(mono) // hop
    level = np.sqrt(np.mean(mono[: frames * hop].reshape(frames, hop) ** 2, 1) + 1e-12)
    level = np.convolve(level, np.ones(9) / 9, "same")
    cuts = [0]
    while (frames - cuts[-1]) / 50 > longest:
        a, b = cuts[-1] + int(shortest * 50), cuts[-1] + int(longest * 50)
        cuts.append(a + int(np.argmin(level[a:b])))
    edges = [c * hop for c in cuts] + [len(mono)]
    return [(a, b) for a, b in zip(edges, edges[1:]) if b - a > rate // 10]


class NoteModel:
    def __init__(self, folder):
        import onnxruntime as ort

        options = ort.SessionOptions()
        options.intra_op_num_threads = 8
        options.log_severity_level = 3
        self.parts = {
            name: ort.InferenceSession(folder / f"{name}.onnx", options, providers=["CPUExecutionProvider"])
            for name in ("encoder", "segmenter", "estimator", "bd2dur")
        }
        self.config = json.loads((folder / "config.json").read_text())

    def find(self, mono, language=None, report=lambda fraction: None, threshold=0.2, presence=0.2):
        """Notes (start, end, midi) in mono audio at the model's rate."""
        rate = self.config["samplerate"]
        code = self.config["languages"].get(LANGUAGES.get(language, ""), 0)
        peak = np.abs(mono).max() or 1.0
        mono = (mono / peak * 0.7).astype(np.float32)
        notes = []
        spans = pieces(mono, rate)
        for number, (a, b) in enumerate(spans):
            notes += self._piece(mono[a:b], a / rate, code, threshold, presence)
            report((number + 1) / len(spans))
        return notes

    def _piece(self, audio, offset, code, threshold, presence):
        length = np.array([len(audio) / self.config["samplerate"]], np.float32)
        x_seg, x_est, mask = self.parts["encoder"].run(None, {"waveform": audio[None], "duration": length})
        known = np.zeros(mask.shape, bool)
        bounds = known
        for step in range(STEPS):
            bounds = self.parts["segmenter"].run(
                None,
                {
                    "x_seg": x_seg, "language": np.array([code]), "known_boundaries": known,
                    "prev_boundaries": bounds, "t": np.array([step / STEPS], np.float32), "maskT": mask,
                    "threshold": np.array(threshold, np.float32), "radius": np.array(2),
                },
            )[0]  # fmt: skip
        durations, valid = self.parts["bd2dur"].run(None, {"boundaries": bounds, "maskT": mask})
        voiced, pitch = self.parts["estimator"].run(
            None,
            {
                "x_est": x_est, "boundaries": bounds, "maskT": mask, "maskN": valid,
                "threshold": np.array(presence, np.float32),
            },
        )  # fmt: skip
        ends = offset + np.cumsum(durations[0])
        return [
            {"start": float(e - d), "end": float(e), "midi": float(p)}
            for e, d, p, sung in zip(ends, durations[0], pitch[0], voiced[0] & valid[0])
            if sung
        ]
