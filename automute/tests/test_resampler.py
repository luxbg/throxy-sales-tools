"""Silent check of live.Resampler: 48 kHz tones (non-commensurate with 32 ms frames) in odd chunk sizes -> 16 kHz frames with no clicks at 512-sample edges."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np
from live import Resampler, FRAME

def edge_ratio(y):
    d2 = np.abs(np.diff(y, 2))  # d2[i] spans samples i..i+2; frame edge between k*512-1 and k*512 -> i = k*512-2, k*512-1
    edge = np.zeros(len(d2), bool); edge[np.r_[[k * FRAME - 2 for k in range(1, len(y) // FRAME)], [k * FRAME - 1 for k in range(1, len(y) // FRAME)]]] = True
    return d2[edge].mean() / d2[~edge].mean(), d2[edge].max() / d2[~edge].max()

for rate in (48000, 44100, 16000):
    t = np.arange(rate * 6) / rate
    x = (0.2 * np.sin(2 * np.pi * 437 * t) + 0.1 * np.sin(2 * np.pi * 1013 * t)).astype(np.float32)
    rs, out, i, rng = Resampler(rate), [], 0, np.random.default_rng(0)
    while i < len(x):
        n = int(rng.choice([128, 300, 512, 777, 1031, 2048])); out += rs(x[i:i + n]); i += n
    y = np.concatenate(out)[FRAME * 4:]  # skip filter warm-up
    mean_r, max_r = edge_ratio(y)
    print(f"{rate} Hz: {len(out)} frames, edge/other 2nd-diff mean {mean_r:.3f}, max {max_r:.3f}")
    assert all(len(f) == FRAME for f in out) and abs(len(out) * FRAME - 6 * 16000) < 2 * FRAME
    assert 0.8 < mean_r < 1.2 and max_r < 1.2, (mean_r, max_r)
print("ok")
# negative control: stateless per-512-chunk resampling (like a filter reset every frame) must be caught
import soxr
t = np.arange(48000 * 3) / 48000; x = (0.2 * np.sin(2 * np.pi * 437 * t)).astype(np.float32)
y = np.concatenate([soxr.resample(x[i:i + 1536], 48000, 16000) for i in range(0, len(x), 1536)])
print(f"control (stateless): edge/other mean {edge_ratio(y)[0]:.2f}"); assert edge_ratio(y)[0] > 1.5
