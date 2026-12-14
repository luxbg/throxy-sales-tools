"""Acoustic features per call per checkpoint (no ASR). Writes features.jsonl: one row per (file, n),
n = seconds of file audio (file starts 1 s before "Call connected", so connect-time t = n - 1).
Run: python3 features.py (system python: onnxruntime + librosa)"""
import json, sys, time, wave
from pathlib import Path
import numpy as np, librosa
HERE = Path(__file__).parent; A = HERE.parent
sys.path.insert(0, str(A.parent))
from bridge import VAD, FRAME, SR
F = FRAME / SR
STEP, NMAX = 0.5, 11.0

def load(f):
    with wave.open(str(A.parent / "live_calls" / f)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768

def segments(p, thr=0.5, gap=0.2, mind=0.1):
    """speech frames -> [(start, end)] in connect-time seconds, short gaps merged."""
    segs, s = [], None
    for i, x in enumerate(np.append(p, 0)):
        if x > thr and s is None: s = i
        elif x <= thr and s is not None: segs.append([s, i]); s = None
    out = []
    for a, b in segs:
        if out and (a - out[-1][1]) * F < gap: out[-1][1] = b
        else: out.append([a, b])
    return [(a * F - 1, b * F - 1) for a, b in out if (b - a) * F >= mind]

def call_frames(a, vad=VAD()):
    """per-frame arrays for the whole call: vad prob, dB, flatness, rolloff, tone ratio/freq, f0."""
    vad.reset(); n = len(a) // FRAME; fr = a[: n * FRAME].reshape(n, FRAME)
    p = np.array([vad(x) for x in fr])
    db = 20 * np.log10(np.sqrt((fr ** 2).mean(1)) + 1e-6)
    S = np.abs(np.fft.rfft(fr * np.hanning(FRAME), axis=1)) ** 2 + 1e-12
    hz = np.fft.rfftfreq(FRAME, 1 / SR)
    flat = np.exp(np.log(S).mean(1)) / S.mean(1)
    c = np.cumsum(S, 1); roll = hz[(c < 0.95 * c[:, -1:]).sum(1)]
    k = S.argmax(1); peak = np.array([S[i, max(0, j - 1): j + 2].sum() for i, j in enumerate(k)]) / S.sum(1)
    f0 = librosa.yin(a[: n * FRAME], fmin=70, fmax=400, sr=SR, frame_length=2048, hop_length=FRAME, center=True)[:n]
    return dict(p=p, db=db, flat=flat, roll=roll, peak=peak, tone_hz=hz[k], f0=f0)

def tones(fr, upto):
    """sustained pure tones (beep / ringback): peak-bin share > 0.7 for >= 0.12 s at a stable frequency."""
    out, run = [], []
    for i in range(upto):
        ok = fr["peak"][i] > 0.7 and fr["db"][i] > -50 and 300 < fr["tone_hz"][i] < 3500
        if ok and (not run or abs(fr["tone_hz"][i] - fr["tone_hz"][run[-1]]) < 40): run.append(i); continue
        if len(run) * F >= 0.12: out.append((round(run[0] * F - 1, 2), round(len(run) * F, 2), int(np.median(fr["tone_hz"][run]))))
        run = [i] if ok else []
    if len(run) * F >= 0.12: out.append((round(run[0] * F - 1, 2), round(len(run) * F, 2), int(np.median(fr["tone_hz"][run]))))
    return out

def feats(fr, n, aiamd):
    m = int(n / F); sl = {k: v[:m] for k, v in fr.items()}
    sp = sl["p"] > 0.5
    segs = segments(sl["p"]); t = n - 1
    tot = sum(b - a for a, b in segs)
    voiced = sp & (sl["f0"] > 75) & (sl["f0"] < 390)
    f0 = sl["f0"][voiced]
    end_rise = None
    if segs:  # pitch slope over the last 0.3 s of the last finished-or-ongoing segment
        b = int((segs[-1][1] + 1) / F); w = [i for i in range(max(0, b - 10), b) if voiced[i]]
        if len(w) >= 4: end_rise = round(float(np.polyfit(np.arange(len(w)), 12 * np.log2(sl["f0"][w]), 1)[0] * len(w)), 1)
    am = [s for e, s in aiamd if e <= n]
    # first turn: speech until the first pause >= 0.6 s (or now), and that pause (ongoing if no speech after it)
    fr_end, gap, k = None, None, 0
    for i in range(1, len(segs) + 1):
        nxt = segs[i][0] if i < len(segs) else t
        if nxt - segs[i - 1][1] >= 0.6 or i == len(segs): fr_end, gap, k = segs[i - 1][1], nxt - segs[i - 1][1], i; break
    first_turn = round(sum(b - a for a, b in segs[:k]), 2) if segs else None
    return dict(
        t=round(t, 2), segs=[(round(a, 2), round(b, 2)) for a, b in segs], speech=round(tot, 2),
        longest=round(max((b - a for a, b in segs), default=0), 2),
        silence_now=round(t - segs[-1][1], 2) if segs else round(n, 2),
        first_onset=round(segs[0][0], 2) if segs else None,
        speech_db=round(float(np.median(sl["db"][sp])), 1) if sp.any() else None,
        floor_db=round(float(np.percentile(sl["db"], 10)), 1),
        loud_std=round(float(sl["db"][sp].std()), 1) if sp.sum() > 5 else None,
        flatness=round(float(10 * np.log10(np.median(sl["flat"][sp] if sp.any() else sl["flat"]))), 1),
        bandwidth_hz=int(np.median(sl["roll"][sp])) if sp.any() else None,
        f0_med=int(np.median(f0)) if len(f0) > 5 else None,
        f0_range_st=round(float(12 * np.log2(np.percentile(f0, 90) / np.percentile(f0, 10))), 1) if len(f0) > 5 else None,
        end_rise_st=end_rise, voiced_share=round(float(voiced.sum() / max(1, sp.sum())), 2),
        tones=tones(fr, m), aiamd=round(am[-1], 3) if am else None,
        first_turn=first_turn, first_pause=round(gap, 2) if gap is not None else None, first_pause_ongoing=k == len(segs),
        max_gap=round(max((segs[i][0] - segs[i - 1][1] for i in range(1, len(segs))), default=0), 2))

def state(d):
    seg = ", ".join(f"{a:+.2f}..{b:+.2f}" for a, b in d["segs"]) or "none"
    L = [f"{d['t']:.1f} s since pickup (audio from -1.0 s; times relative to pickup).",
         f"Speech segments: {seg}.",
         f"Speech total {d['speech']} s in {len(d['segs'])} segment(s), longest {d['longest']} s, silence since last speech {d['silence_now']} s."]
    if d["first_turn"] is not None:
        L.append(f"First turn: {d['first_turn']} s of speech, then " + (f"silence for {d['first_pause']} s so far (no speech since)." if d["first_pause_ongoing"]
                 else f"a pause of {d['first_pause']} s, then more speech.") + f" Longest gap between speech: {d['max_gap']} s.")
    if d["speech_db"] is not None:
        L.append(f"Level: speech {d['speech_db']} dB, noise floor {d['floor_db']} dB, loudness spread {d['loud_std']} dB.")
        L.append(f"Spectrum: bandwidth {d['bandwidth_hz']} Hz, flatness {d["flatness"]} dB, voiced share {d['voiced_share']}.")
        if d["f0_med"]: L.append(f"Pitch: median {d['f0_med']} Hz, range {d['f0_range_st']} semitones, end slope {d['end_rise_st']} semitones.")
    else: L.append(f"Noise floor {d['floor_db']} dB.")
    L.append("Pure tones: " + (", ".join(f"{hz} Hz at {t:+.2f} s for {du} s" for t, du, hz in d["tones"]) or "none") + ".")
    if d["aiamd"] is not None: L.append(f"Audio answering-machine model P(machine): {d['aiamd']}.")
    return "\n".join(L)

if __name__ == "__main__":
    calls = [json.loads(l) for l in open(A / "e2e/events.jsonl")]
    AI = {d["file"]: d["steps"] for d in map(json.loads, open(A / "amd_eval/scores/aiamd.jsonl"))}
    with open(HERE / "features.jsonl", "w") as out:
        for c in calls:
            a = load(c["file"]); t0 = time.perf_counter(); fr = call_frames(a); ms_call = (time.perf_counter() - t0) * 1000
            dur = len(a) / SR; ns = np.arange(STEP, min(dur, NMAX) + 1e-9, STEP)
            if not len(ns) or ns[-1] < min(dur, NMAX) - 0.05: ns = np.append(ns, round(min(dur, NMAX), 2))
            for n in ns:
                d = feats(fr, float(n), AI.get(c["file"], []))
                out.write(json.dumps({"file": c["file"], "label": c["label"], "sub": c["sub"], "part": c["part"], "n": round(float(n), 2),
                                      "ms": round(ms_call * min(1, n / dur), 1), **d, "state": state(d)}, ensure_ascii=False) + "\n")
    print("ok")
