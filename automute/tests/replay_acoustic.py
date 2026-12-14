"""Silent replay of all non-split labelled calls (research/jev_no_asr tune+test minus research/e2e/midcall_files.json) through acoustic.Acoustic
(the class live.py runs) on the policy_user.py clock: file start = 1 s pre-roll, each check applies at t + feature ms + Jev ms.
Jev answers come from research/jev_no_asr/verdicts_feat_v2.jsonl (same probs + latencies the reference used). Reads WAVs, plays nothing.
  python3 tests/replay_acoustic.py [any|rule_only] [notimeout]
  python3 tests/replay_acoustic.py real [N]   -> live Jev (jev-1.14.0) on Lead R + N calls (all humans first): per-step latency
notimeout: no 1.5 s Jev cut-off, to compare event-for-event with research/jev_no_asr/policy_user.jsonl."""
import json, sys, time, wave
from pathlib import Path
import numpy as np
A = Path(__file__).resolve().parent.parent; sys.path.insert(0, str(A))
import acoustic
from acoustic import Acoustic, FRAME, SR

dis = next((x for x in sys.argv[1:] if x in ("any", "rule_only", "jev")), "any")
if "notimeout" in sys.argv: acoustic.JEV_TIMEOUT = 99
V = {}
for d in map(json.loads, open(A / "research/jev_no_asr/verdicts_feat_v2.jsonl")): V.setdefault(d["file"], {})[d["n"]] = d
REF = {d["file"]: d for d in map(json.loads, open(A / "research/jev_no_asr/policy_user.jsonl"))}
mid = set(json.load(open(A / "research/e2e/midcall_files.json")))
files = [f for f in REF if f not in mid]

class Cached:
    def __init__(self, f): self.s = V[f]; self.lat = []
    def jev(self, st):
        n = round(float(st.split(" s since")[0]) + 1, 2); n = n if n in self.s else min(self.s, key=lambda k: abs(k - n)); d = self.s[n]  # state shows t to 0.1 s
        ms = d["jev_ms"] + d["ms"] / n * 0.5  # reference latency: Jev + streaming feature compute
        self.lat.append(ms); return d["probs"], ms

class Timed:  # live Jev, records latency
    def __init__(self, j): self.j, self.lat = j, []
    def jev(self, st): probs, ms = self.j.jev(st); self.lat.append(ms); return probs, ms

class Always:  # adversarial: Jev says machine at every check
    lat = []
    def jev(self, st): return {"voicemail": 0.99, "human": 0.0}, 300

ROBBIE = next((A / "live_calls").glob("20261127-170111-*.wav")).name  # "what dialer are you using" call

def replay(f, jev=None):
    with wave.open(str(A / "live_calls" / f)) as w: a = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
    fr = [a[i:i + FRAME] for i in range(0, len(a) - FRAME + 1, FRAME)]
    jev = jev or Cached(f); x = Acoustic(jev, lambda m: None, sim=True, disagree=dis)
    if isinstance(jev, Cached):  # cached latency already holds the reference's feature time; measured ms would add machine-load jitter
        x._check = lambda *a, chk=x._check: {**chk(*a), "feat_ms": 0}
    for y in fr[:31]: x.audio(y)
    x.dom({"connected": True, "name": "replay", "phone": "", "inbound": False})
    vad, step = [], []
    for y in fr[31:]:
        t = time.perf_counter(); x.audio(y); step.append((time.perf_counter() - t) * 1000); vad.append(x.vad_ms)
    c = x.call; end = len(a) / SR  # recording ended mid-step: like the reference, that partial step still gets a check
    n_end = round(end, 2)
    if n_end in V.get(f, {}) and n_end > c["n"] * 0.5 and n_end - 1 <= acoustic.UNTIL and c["state"] != "hangup":
        r = x._check(c, n_end, a, c["p"]); x.pending.append((n_end - 1 + (r["feat_ms"] + r["jev_ms"]) / 1000, r))
    for tt, r in sorted(x.pending, key=lambda z: z[0]): c["rule"].t = max(c["rule"].t, tt); x.result(r)
    un = next((e[0] for e in c["log"] if e[1] == "unmuted"), None); hu = next((e[0] for e in c["log"] if e[1] == "hangup"), None)
    if un is not None and un > end - 1: un = None  # reference: an unmute after the recording ended was never heard
    act = "hangup" if hu is not None and un is None else "unmute+hangup" if hu is not None else "unmute" if un is not None else "muted"
    return {"file": f, "label": REF[f]["label"] if f in REF else "human", "sub": REF[f]["sub"] if f in REF else None, "act": act, "un": un, "hu": hu, "log": c["log"],
            "vad_ms": float(np.mean(vad or [0])), "frame_ms_max": max(step, default=0), "jev_ms": jev.lat}

def summary(rs, name, key=lambda r: (r["act"], r["un"], r["hu"])):
    hum = [r for r in rs if r["label"] == "human"]; talk = [r for r in rs if r["label"] == "machine" and r["sub"] != "silence"]
    un = sorted(key(r)[1] for r in hum if key(r)[1] is not None)
    heard = [r for r in talk if key(r)[1] is not None]
    pct = lambda q: un[min(len(un) - 1, int(len(un) * q))]
    print(f"{name}: {len(hum)} humans | hung up {sum(key(r)[2] is not None for r in hum)} | never unmuted "
          f"{[r['file'][16:40] for r in hum if key(r)[1] is None]} | unmute p50 {np.percentile(un, 50):.2f} p90 {np.percentile(un, 90):.2f} max {un[-1]:.2f}"
          f" | talking machines heard {len(heard)}/{len(talk)} (re-muted {sum(key(r)[0] == 'unmute+hangup' for r in heard)})")

if __name__ == "__main__":
    if "real" in sys.argv:
        k = int(sys.argv[-1]) if sys.argv[-1].isdigit() else 30
        hum = [f for f in files if REF[f]["label"] == "human"]; mac = [f for f in files if REF[f]["label"] != "human"]
        live = acoustic.Jev(); res = []
        for f in [ROBBIE] + hum + mac[:: max(1, len(mac) // max(1, k - len(hum)))][: max(0, k - len(hum))]:
            r = replay(f, Timed(live)); res.append(r)
            print(f[:48], r["act"], "unmute", r["un"] and round(r["un"], 2), "hangup", r["hu"] and round(r["hu"], 2), "| ref", REF.get(f, {}).get("final_action"), flush=True)
        v = sorted(x for r in res for x in r["jev_ms"])
        print(f"live Jev: {len(v)} requests, p50 {v[len(v)//2]} ms p90 {v[int(len(v)*.9)]} ms max {v[-1]} ms, >1.5 s (rule alone) {sum(x >= 1500 for x in v)}")
        same = sum(r["act"] == REF[r["file"]]["final_action"] for r in res if r["file"] in REF)
        print(f"same final action as policy_user.py: {same}/{len(res) - 1}; humans hung up: {sum(r['hu'] is not None for r in res if r['label'] == 'human')}")
        sys.exit()
    res = [replay(f) for f in files]
    with open(A / f"tests/replay_acoustic_{dis}.jsonl", "w") as fh:
        for r in res: fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    summary(res, f"replay ({dis}{', no Jev cut-off' if acoustic.JEV_TIMEOUT > 9 else ''})")
    summary([REF[r["file"]] | {"label": r["label"]} for r in res], "policy_user.py (same calls)",
            key=lambda r: (r["final_action"], r["unmute_t"], r["hangup_t"]))
    diff = [r for r in res if (r["act"], ) != (REF[r["file"]]["final_action"], ) or
            any(a is not None and b is not None and abs(a - b) > 0.1 for a, b in ((r["un"], REF[r["file"]]["unmute_t"]), (r["hu"], REF[r["file"]]["hangup_t"])))]
    print(f"event match vs policy_user.py (same action, times within 0.1 s): {len(res) - len(diff)}/{len(res)}")
    for r in diff[:12]: print("  DIFF", r["file"][:45], r["act"], r["un"] and round(r["un"], 2), r["hu"] and round(r["hu"], 2), "| ref",
                              REF[r["file"]]["final_action"], REF[r["file"]]["unmute_t"], REF[r["file"]]["hangup_t"])
    rb = replay(ROBBIE, Always())
    print("Lead R, Jev always 'machine':", rb["act"], "unmute", rb["un"] and round(rb["un"], 2), "hangup", rb["hu"], rb["log"])
    print(f"per frame: VAD {np.mean([r['vad_ms'] for r in res]):.2f} ms mean, audio() worst {max(r['frame_ms_max'] for r in res):.1f} ms (32 ms budget)")
