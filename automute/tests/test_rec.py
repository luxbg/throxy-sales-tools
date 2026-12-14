"""Stereo recording: call left, mic right, pairing by frame identity, load() round trip, mono back-compat, size-capped prune."""
import gc, json, os, sys, tempfile, wave, weakref
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).parent.parent))
import live
from live import FRAME, SR, MIC, Resampler

d = tempfile.mkdtemp(); live.CALLS = d
frames = Resampler(48000)(np.random.randn(48000).astype(np.float32) * 0.1)  # 1 s -> 31 frames
for i, f in enumerate(frames):
    MIC[id(f)] = np.full(FRAME, i / 100, np.float32); weakref.finalize(f, MIC.pop, id(f), None)
live.save("A|+1", frames[:-1] + [np.zeros(FRAME, np.float32)], {"connect_s": 0.5, "log": [[0.8, "unmuted", "timing"]]})  # last frame: no mic
(f,) = [x for x in os.listdir(d) if x.endswith(".wav")]
assert json.load(open(Path(d) / (f[:-4] + ".json")))["log"] == [[0.8, "unmuted", "timing"]]  # dashboard sidecar
call, mic = live.load(Path(d) / f)
assert len(call) == len(mic) == len(frames) * FRAME > 0
assert np.allclose(call[:FRAME], frames[0], atol=1e-4) and np.allclose(mic[5 * FRAME], 0.05, atol=1e-4) and not mic[-FRAME:].any()
n = len(MIC); del frames; gc.collect(); assert len(MIC) == 0 < n, "MIC entries must go with their frames"

with wave.open(os.path.join(d, "20200101-000000-old.wav"), "wb") as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR); w.writeframes(np.zeros(SR, np.int16).tobytes())
c, m = live.load(Path(d) / "20200101-000000-old.wav"); assert len(c) == SR and m is None

live.prune(cap=os.path.getsize(Path(d) / f))  # over cap: the oldest (2020) file goes first, the new one stays
assert sorted(os.listdir(d)) == sorted([f, f[:-4] + ".json"])
live.prune(cap=0); assert os.listdir(d) == [], "pruning a recording removes its sidecar"
print("ok")
