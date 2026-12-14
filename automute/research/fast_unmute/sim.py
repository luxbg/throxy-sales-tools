"""Fast-unmute simulator: Silero VAD timing rule for UNMUTE + the existing Qwen3/Jev v8 verdicts for HANG UP.

Times are seconds from "Call connected" (file time - 1 s pre-roll). The timing rule sees the pre-roll too.

Per call, streaming over 32 ms VAD frames (vad.npz from vad_frames.py):
  - Jev v8 step n (audio[0:n s] of the file) is ready at n - 1 + its measured ASR+Jev latency.
    hang up if P(vm)+P(screener)+P(menu) >= H   (before OR after unmute: after = re-mute + hang up)
  - timing unmute = rule.FastUnmute (only while t <= TMAX, and only if not hung up yet):
      0 < speech so far <= SMAX s and the current silence >= GAP s   -> unmute (greeting + pause)
      no speech at all since the start of the pre-roll and t >= TSIL   -> unmute (silent pickup)
  - GATE=<engine>: at a 0.4 s pause (speech <= 1.2 s, t <= 3 s), unmute if that engine's text is a bare greeting
  - VETO: skip the timing unmute while AIAMD p(machine) so far >= VETO
  - fallback after TMAX: the v8 policy as live (U = 0.7, T = 3, S = 2).
Machine audio heard = VAD speech (p > 0.5) between unmute and re-mute (or recording end).

Run:
  python3 sim.py                 sweep on tune (only 0-human-hangup rows printed)
  python3 sim.py rule THR GAP SMAX TSIL TMAX [gate=ENGINE] [veto=P] [test]   one setting, tune (+ held-out), mistakes
  python3 sim.py baseline        v8 alone, same clock, tune + test
"""
import json, collections, re, sys
import numpy as np
from pathlib import Path
HERE = Path(__file__).parent; R = HERE.parent
sys.path.insert(0, str(HERE)); from rule import FastUnmute
F = 0.032  # Silero frame (512 samples @16 kHz)
H_, U_, T_, S_ = 0.7, 0.7, 3, 2  # v8 recommended policy (jev_sim/PROMPT_REPORT.md)

LAB = {d["file"]: d for d in map(json.loads, open(R / "amd_eval/labels.jsonl"))
       if d["label"] in ("human", "machine") and not d["ann"]}
SPLIT = json.load(open(R / "jev_sim/split.json"))
VAD = np.load(HERE / "vad.npz")
AIAMD = {d["file"]: d["steps"] for d in map(json.loads, open(R / "amd_eval/scores/aiamd.jsonl"))}  # [(file_t, p_machine)]
ASR = collections.defaultdict(dict)  # file -> {pause t: row} from asr_gate.py (optional)
if (HERE / "asr_events.jsonl").exists():
    for d in map(json.loads, open(HERE / "asr_events.jsonl")): ASR[d["file"]][d["t"]] = d
sys.path.insert(0, str(R.parent)); import bridge  # read-only: GREET lexicon + RULES regexes

SPEAKING = re.compile(r"\W*((hello|hi|yes|yeah|ja|oui|hallo)\W+)?(\w+\W+){0,2}(speaking|am apparat|à l'appareil|al habla)\W*", re.I)
def is_greeting(text):  # bare greeting / "who is this" (bridge.greeting) or "<name> speaking", and no machine phrase
    return bool(text) and (bridge.greeting(text) or (bool(SPEAKING.fullmatch(text)) and not bridge.rule(text)))

V8 = collections.defaultdict(dict)
for d in map(json.loads, open(R / "jev_sim/verdicts_v8.jsonl")):
    if d.get("probs") and d["file"] in LAB: V8[d["file"]][d["n"]] = d

def v8_events(f):
    """[(t_ready, n, 'hangup'|'unmute'|None)] for the v8 policy, per second."""
    s, out = V8[f], []
    for n in sorted(s):
        p, t = s[n]["probs"], s[n]["text"].strip()
        ready = n - 1 + (s[n]["ms"] + s[n].get("jev_ms", 300)) / 1000
        a = None
        if p.get("voicemail", 0) + p.get("call_screener", 0) + p.get("phone_menu", 0) >= H_: a = "hangup"
        elif p.get("human", 0) >= U_ or (n >= T_ and not t) or \
                (n >= T_ and t and all(s.get(k, {}).get("text", "").strip() == t for k in range(n - S_, n))): a = "unmute"
        out.append((ready, n, a))
    return out

def simulate(f, thr=None, gap=0.8, smax=0.8, tsil=0.8, tmax=3.0, veto=None, gate=None):
    """-> (action, t_unmute, t_hangup, machine_speech_heard_s). thr=None: v8 baseline only."""
    p = VAD[f].astype(np.float32); end = len(p) * F - 1
    ev = v8_events(f); hang = next((t for t, n, a in ev if a == "hangup"), None)
    t_un = None
    if thr is not None:
        r = FastUnmute(thr, gap, smax, tsil, tmax)
        for i, x in enumerate(p):
            fire, t = r.feed(x), round((i + 1) * F - 1, 3)
            if (hang is not None and t >= hang) or t > tmax: break
            if gate and t in ASR[f] and is_greeting(ASR[f][t][gate]):  # greeting + 0.4 s pause -> unmute once text is ready
                t_un = t + ASR[f][t][gate + "_ms"] / 1000; break
            if fire:
                if veto and max([q for ft, q in AIAMD.get(f, []) if ft - 1 <= t] or [0]) >= veto: break  # audio-model veto
                t_un = t; break
    if t_un is None:  # v8 decides (locks): first hangup or unmute
        first = next(((t, a) for t, n, a in ev if a), None)
        if first is None: return "muted", None, None, 0.0
        if first[1] == "hangup": return "hangup", None, first[0], 0.0
        t_un = first[0]; hang = None if thr is None else hang  # baseline: unmute locks, no later hang-up
    if t_un > end: return "muted", None, None, 0.0
    cut = hang is not None and hang > t_un
    heard = float((p[int((t_un + 1) / F): int((min(hang if cut else end, end) + 1) / F)] > 0.5).sum() * F)
    return ("unmute+hangup" if cut else "unmute"), t_un, hang, heard

def stats(part, **kw):
    fs = [f for f in LAB if SPLIT.get(f) == part]
    res = {f: simulate(f, **kw) for f in fs}
    hum = [f for f in fs if LAB[f]["label"] == "human"]
    mac = [f for f in fs if LAB[f]["label"] == "machine"]; talk = [f for f in mac if LAB[f]["sub"] != "silence"]
    tu = sorted(res[f][1] for f in hum if res[f][1] is not None)
    q = lambda x: round(float(np.percentile(tu, x)), 2) if tu else None
    heard = [f for f in talk if res[f][1] is not None]
    return dict(n_h=len(hum), n_m=len(mac),
                hum_hung=sum(res[f][2] is not None for f in hum), hum_never=sum(res[f][1] is None for f in hum),
                p50=q(50), p90=q(90), max=round(tu[-1], 2) if tu else None,
                mac_hung_before=sum(res[f][0] == "hangup" for f in mac),
                talk_heard=len(heard), talk_heard_then_cut=sum(res[f][0] == "unmute+hangup" for f in heard),
                heard_s=round(sum(res[f][3] for f in heard), 1),
                heard_s_max=round(max([res[f][3] for f in heard] or [0]), 1),
                silent_heard=sum(res[f][1] is not None for f in mac if LAB[f]["sub"] == "silence"),
                mac_muted=sum(res[f][0] == "muted" for f in mac)), res

def show(part, res):
    for f, (a, tu, th, h) in sorted(res.items()):
        d = LAB[f]
        bad = (d["label"] == "human" and (th is not None or tu is None or tu > 1.5)) or \
              (d["label"] == "machine" and d["sub"] != "silence" and tu is not None)
        if bad:
            txt = " | ".join(f"{n}:{V8[f][n]['text']}" for n in sorted(V8[f]))[:160]
            print(f"  {part} {d['label']}/{d['sub']} {f[9:15]} {a} unmute@{tu and round(tu, 2)} hang@{th and round(th, 2)} heard={h:.1f}s  {txt}")

if __name__ == "__main__":
    a = sys.argv[1:]
    if a and a[0] == "baseline":
        for part in ("tune", "test"): print(part, stats(part)[0])
    elif a and a[0] == "rule":
        kw = dict(zip(("thr", "gap", "smax", "tsil", "tmax"), map(float, a[1:6])))
        for x in a[6:]:
            if "=" in x: k, v = x.split("="); kw[k] = float(v) if k == "veto" else v
        for part in ("tune", "test")[: 2 if "test" in a else 1]:
            st, res = stats(part, **kw); print(part, st); show(part, res)
    else:
        import itertools
        print("thr gap smax tsil tmax | hum_hung never p50 p90 max | talking heard (cut) heard_s | silent heard | mac hung")
        for thr, gap, smax, tsil, tmax in itertools.product((0.5, 0.7), (0.5, 0.6, 0.7, 0.8, 0.9, 1.0), (0.8, 1.2, 1.6),
                                                            (0.6, 0.8, 1.0, 1.2), (2.0, 3.0)):
            st, _ = stats("tune", thr=thr, gap=gap, smax=smax, tsil=tsil, tmax=tmax)
            if st["hum_hung"] == 0:
                print(thr, gap, smax, tsil, tmax, "|", st["hum_never"], st["p50"], st["p90"], st["max"], "|",
                      st["talk_heard"], f"({st['talk_heard_then_cut']})", st["heard_s"], "|", st["silent_heard"], "|", st["mac_hung_before"])
