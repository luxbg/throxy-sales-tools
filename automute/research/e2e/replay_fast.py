"""STALE: imports fast.Text, removed with the Qwen3 path (2026-11-28); kept for the record.
Replay live_calls/*.wav through fast.Fast (the code live.py runs) with the real Qwen3 + Jev text side, on a
simulated clock: text verdicts apply at t + measured ASR + Jev ms. File start = 1 s pre-roll, as in e2e/sim.py.
Writes e2e/replay_fast.jsonl (resumable). Run: python3 e2e/replay_fast.py [limit]"""
import glob, json, os, sys, time, wave
from pathlib import Path
import numpy as np
HERE = Path(__file__).parent; A = HERE.parent
sys.path.insert(0, str(A.parent))
from fast import Fast, Text, FRAME, SR
OUT = HERE / "replay_fast.jsonl"
done = {json.loads(l)["file"] for l in open(OUT)} if OUT.exists() else set()
files = sorted(f for f in os.listdir(A.parent / "live_calls") if f[:8].isdigit() and f.endswith(".wav") and f not in done)
files = files[: int(sys.argv[1])] if len(sys.argv) > 1 else files
text = Text()
steps, msgs = [], []
def timed(audio, lang, hist):
    r = text(audio, lang, hist); steps.append({"n": len(audio) // SR, "asr_ms": r["asr_ms"], "jev_ms": r["jev_ms"], "text": r["text"], "probs": r["probs"]}); return r
for f in files:
    with wave.open(str(A.parent / "live_calls" / f)) as w: a = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
    phone = f.rsplit("_", 1)[-1][:-4] if "_+" in f else ""
    steps.clear(); msgs.clear(); fa = Fast(timed, msgs.append, sim=True)
    fr = [a[i:i + FRAME] for i in range(0, min(len(a), 13 * SR) - FRAME + 1, FRAME)]
    for x in fr[:31]: fa.audio(x)
    fa.dom({"connected": True, "name": "replay", "phone": phone, "inbound": False})
    t = time.perf_counter()
    for x in fr[31:]: fa.audio(x)
    vad_ms = (time.perf_counter() - t) * 1000 / max(1, len(fr) - 31)
    c = fa.call  # end of recording: like e2e/sim.py, the last partial second still gets a verdict, and late verdicts count
    n = int(np.ceil(min(len(a), 13 * SR) / SR))
    if n > c["n"] and n <= 10 and c["state"] != "hangup":
        c["n"] = n; r = fa._run(c["cid"], n, a[: n * SR], c["lang"], dict(c["hist"]))
        fa.pending.append((c["rule"].t + (r["asr_ms"] + r["jev_ms"]) / 1000, r))
    for tt, r in sorted(fa.pending, key=lambda x: x[0]):
        c["rule"].t = max(c["rule"].t, tt); fa.result(r)  # log times = verdict arrival
    rec = {"file": f, "dur": round(len(a) / SR - 1, 2), "log": fa.call["log"], "steps": steps[:], "frame_ms": round(vad_ms, 3)}
    with open(OUT, "a") as fh: fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print(f[:60], rec["log"], flush=True)
