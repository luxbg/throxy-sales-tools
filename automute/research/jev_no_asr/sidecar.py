"""Synthetic "picks up mid side-conversation" humans: real human speech from these calls (VAD segments of one call,
same voice), concatenated with no pause to L s, placed at offset o s from pickup in a 1 s pre-roll + silence file.
Runs the local rule and Jev feat_v2 at every 0.5 s check (t <= 5) and prints how close each came. Never plays audio.
Run: python3 sidecar.py   -> sidecar.jsonl"""
import json
import numpy as np
import jev
from combo import rule, pm  # before features: it puts the repo root first on sys.path
from features import load, call_frames, feats, state, SR
Q = json.load(open("prompts/feat_v2.json"))
CASES = [(2.0, -0.5), (2.5, -0.5), (3.0, 0.2), (2.5, -1.0), (4.0, -0.5)]  # (speech seconds, start rel. to pickup)

def human_speech(f):
    last = [d for d in map(json.loads, open("features.jsonl")) if d["file"] == f][-1]
    a = load(f)
    return np.concatenate([a[int((s + 1) * SR): int((e + 1) * SR)] for s, e in last["segs"]] or [np.zeros(0)])

if __name__ == "__main__":
    rows = [json.loads(l) for l in open("features.jsonl")]
    last = {}
    for d in rows: last[d["file"]] = d
    hum = sorted((f for f, d in last.items() if d["label"] == "human"), key=lambda f: -last[f]["speech"])  # most speech first
    out = open("sidecar.jsonl", "w")
    for (L, off), f in zip(CASES, hum):
        sp = human_speech(f)[: int(L * SR)]
        a = np.zeros(int(7 * SR), np.float32); s0 = int((1 + off) * SR); a[s0: s0 + len(sp)] = sp
        fr = call_frames(a); res = []
        for n in np.arange(0.5, 6.01, 0.5):
            d = feats(fr, float(n), [])
            r = jev.ask(state(d), Q)
            p = pm(r["answers"]["who_answered"]["probabilities"]) if "answers" in r else None
            res.append({"n": float(n), "rule": bool(rule(d)), "first_turn": d["first_turn"], "ongoing": d["first_pause_ongoing"],
                        "jev_pm": p, "tok": r.get("tok")})
        row = {"src": f, "L": L, "off": off, "speech_used": round(len(sp) / SR, 2), "checks": res,
               "rule_fires": any(x["rule"] for x in res), "jev_max": max(x["jev_pm"] or 0 for x in res),
               "and_same": any(x["rule"] and (x["jev_pm"] or 0) >= 0.5 for x in res)}
        out.write(json.dumps(row) + "\n"); out.flush()
        print(f"L {L} off {off:+} ({row['speech_used']} s from {f[9:30]}): rule fires {row['rule_fires']} "
              f"(first t {next((x['n'] - 1 for x in res if x['rule']), None)}), Jev max P(machine) {row['jev_max']:.2f}, AND {row['and_same']}")
