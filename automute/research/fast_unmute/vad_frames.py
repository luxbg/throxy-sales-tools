"""Silero VAD prob per 32 ms frame for every call -> vad.npz (file -> float16 array). Same model/framing as bridge.VAD."""
import sys, numpy as np, soundfile as sf, onnxruntime as ort
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
s = ort.InferenceSession(str(ROOT.parent / "silero_vad_v6.onnx"))
out = {}
for f in sorted((ROOT.parent / "live_calls").glob("20261127-*.wav")):
    a, sr = sf.read(f, dtype="float32"); assert sr == 16000, f
    if a.ndim > 1: a = a.mean(1)
    h = np.zeros((1, 1, 128), np.float32); c = h.copy(); ctx = np.zeros(64, np.float32); ps = []
    for i in range(0, len(a) - 511, 512):
        fr = a[i:i + 512]; x = np.concatenate([ctx, fr])[None]; ctx = fr[-64:]
        p, h, c = s.run(None, {"input": x, "h": h, "c": c}); ps.append(float(p.ravel()[0]))
    out[f.name] = np.array(ps, np.float16)
np.savez_compressed(Path(__file__).parent / "vad.npz", **out)
print(len(out))
