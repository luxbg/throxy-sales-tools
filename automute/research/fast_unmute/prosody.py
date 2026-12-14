"""Idea 4: does the first utterance end with rising pitch ("Hello?") more in humans than in machines?
F0 (pyin) slope over the last 40 % of voiced frames of the first utterance that is followed by >= 0.4 s pause."""
import json, numpy as np, soundfile as sf, librosa
from sim import LAB, VAD, F, SPLIT
from pathlib import Path
out = {}
for f, d in LAB.items():
    p = VAD[f].astype(np.float32) > 0.7; s = e = None; sil = 0
    for i, x in enumerate(p):
        if x: s = i if s is None else s; e = i; sil = 0
        elif s is not None:
            sil += 1
            if sil * F >= 0.4: break
    if s is None or sil * F < 0.4 or (i + 1) * F - 1 > 3: continue
    a, sr = sf.read(Path("../../live_calls") / f, dtype="float32")
    seg = a[s * 512:(e + 1) * 512]
    if len(seg) < 0.15 * sr: continue
    f0, vf, _ = librosa.pyin(seg, fmin=70, fmax=400, sr=sr, frame_length=1024, hop_length=160)
    v = np.log2(f0[vf]) if vf.any() else np.array([])
    if len(v) < 6: continue
    tail = v[int(len(v) * 0.6):]; slope = np.polyfit(np.arange(len(tail)) * 0.01, tail * 12, 1)[0]  # semitones / s
    out[f] = slope
for cls in ("human", "machine"):
    xs = np.array([v for f, v in out.items() if LAB[f]["label"] == cls and LAB[f]["sub"] != "silence"])
    print(cls, len(xs), "slope st/s pct10/50/90:", np.percentile(xs, [10, 50, 90]).round(1), "rising (>+10 st/s):", (xs > 10).mean().round(2))
json.dump(out, open("prosody.json", "w"))
