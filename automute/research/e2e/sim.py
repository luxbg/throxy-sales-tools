"""Step 3: replay each call on a clock from "Call connected" (t=0; file starts at t=-1 pre-roll).
- Silero VAD per 32 ms frame -> fast_unmute.rule.FastUnmute (unmute on timing).
- Jev v8 verdict for second n (audio 0..n) lands at t = n - 1 + asr_ms + jev_ms (measured).
  P(machine) >= H -> hang up (re-mute first if already unmuted). Fallback unmute: P(human) >= U, empty at T, text unchanged S s.
Writes events.jsonl and prints the summary. Run with ../asr_bench/.venv/bin/python sim.py"""
import json, sys, wave
from pathlib import Path
import numpy as np
HERE = Path(__file__).parent; A = HERE.parent
sys.path[:0] = [str(A.parent), str(A / "fast_unmute")]
from bridge import VAD, FRAME, SR
from rule import FastUnmute
H, U, T, S, JEV_UNTIL = 0.7, 0.7, 3, 2, 10
split = json.load(open(A / "jev_sim/split.json"))
LAB = {d["file"]: d for d in map(json.loads, open(A / "amd_eval/labels.jsonl"))}
V = {}
for d in map(json.loads, open(HERE / "verdicts.jsonl")):
    if d.get("probs"): V.setdefault(d["file"], {})[d["n"]] = d

def load(f):
    with wave.open(str(A.parent / "live_calls" / f)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768

def simulate(f, vad=VAD()):
    a, steps, ev = load(f), V.get(f, {}), []
    vad.reset(); r = FastUnmute()
    for i in range(len(a) // FRAME):
        if r.feed(vad(a[i * FRAME:(i + 1) * FRAME])): ev.append((round(r.t, 2), "unmute", "timing")); break
    for n in sorted(steps):
        if n > JEV_UNTIL: break
        d = steps[n]; p = d["probs"]; txt = d["text"].strip()
        t = round(n - 1 + (d["ms"] + d["jev_ms"]) / 1000, 2)
        pm = p.get("voicemail", 0) + p.get("call_screener", 0) + p.get("phone_menu", 0)
        if pm >= H: ev.append((t, "hangup", f"P(machine) {pm:.2f}: {txt[:60]}")); break
        why = ("P(human) %.2f" % p["human"] if p.get("human", 0) >= U else "silent at %d s" % n if n >= T and not txt else
               "same text %d s" % S if n >= T and txt and all(steps.get(k, {}).get("text", "").strip() == txt for k in range(n - S, n)) else None)
        if why: ev.append((t, "unmute", why))
    ev.sort()
    out, state = [], "muted"  # keep the first unmute; a hang-up after it means re-mute + hang up
    for t, act, why in ev:
        if act == "unmute" and state == "muted": out.append((t, "unmute", why)); state = "live"
        elif act == "hangup": out.append((t, "remute+hangup" if state == "live" else "hangup", why)); break
    return {"file": f, "label": LAB[f]["label"], "sub": LAB[f]["sub"], "part": split.get(f), "dur": round(len(a) / SR - 1, 2), "events": out}

if __name__ == "__main__":
    res = [simulate(f) for f in V]
    with open(HERE / "events.jsonl", "w") as fh:
        for r in res: fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    for part in ("tune", "test", None):
        rs = [r for r in res if part is None or r["part"] == part]
        hum = [r for r in rs if r["label"] == "human"]; mac = [r for r in rs if r["label"] == "machine"]
        first = lambda r: r["events"][0] if r["events"] else (None, "muted", "")
        un = sorted(first(r)[0] for r in hum if first(r)[1] == "unmute")
        heard = [r for r in mac if first(r)[1] == "unmute" and r["sub"] != "silence"]
        def exposure(r):  # seconds of machine audio heard: unmute -> re-mute or call end
            t0 = r["events"][0][0]; t1 = r["events"][1][0] if len(r["events"]) > 1 else r["dur"]
            return max(0.0, min(t1, r["dur"]) - t0)
        print(f"== {part or 'all'}: {len(hum)} humans, {len(mac)} machines")
        print(f"humans hung up {sum(any('hangup' in e[1] for e in r['events']) for r in hum)} | never unmuted {len(hum) - len(un)}"
              f" | unmute p50 {un[len(un)//2]:.2f} s p90 {un[int(len(un)*.9)]:.2f} s")
        print(f"talking machines heard {len(heard)} (re-muted {sum(len(r['events']) > 1 for r in heard)}), "
              f"machine audio heard {sum(map(exposure, heard)):.1f} s | hung up while muted {sum(first(r)[1] == 'hangup' for r in mac)}"
              f" | muted to end {sum(first(r)[1] == 'muted' for r in mac)}")
