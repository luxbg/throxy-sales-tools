"""User policy: hang up only when the local rule AND Jev feat_v2 both say machine; unmute as soon as they disagree
(on top of the timing unmute, whichever is first); otherwise stay muted. Both rules only act while t <= 5 s.
No P(human) fallback. A hang-up after an unmute = re-mute + hang up. No new Jev calls.
Run: python3 policy_user.py  -> prints tune/test rows, writes policy_user.jsonl"""
import json
import numpy as np
import replay
from combo import J, F, rule, pm, H, UNTIL
fs = replay.fs

def checks(f):
    out = []
    for n in sorted(J[f]):
        j = J[f][n]; t = n - 1; r = bool(rule(F[(f, n)])); jm = pm(j["probs"]) >= H
        act = None if t > UNTIL else "hangup" if r and jm else "unmute" if r != jm else None
        ready = t + (j["ms"] / n * 0.5 + j["jev_ms"]) / 1000  # every action needs Jev's answer
        out.append({"t": round(t, 2), "ready": round(ready, 3), "rule_says": "machine" if r else "not machine",
                    "jev_choice": j["choice"], "jev_probs": j["probs"], "action": act})
    return out

def simulate(f, thr=0.7, gap=0.8, smax=0.8, tsil=0.8, tmax=3.0, **_):
    p = fs.VAD[f].astype(np.float32); end = len(p) * F_ - 1
    ev = checks(f)
    hang0 = next((c["ready"] for c in ev if c["action"] == "hangup"), None)
    t_tim = None; r = fs.FastUnmute(thr, gap, smax, tsil, tmax)
    for i, x in enumerate(p):
        fire, t = r.feed(x), round((i + 1) * F_ - 1, 3)
        if (hang0 is not None and t >= hang0) or t > tmax: break
        if fire: t_tim = t; break
    t_dis = next((c["ready"] for c in ev if c["action"] == "unmute" and (hang0 is None or c["ready"] < hang0)), None)
    t_un = min([x for x in (t_tim, t_dis) if x is not None], default=None)
    if t_un is None or t_un > end:
        return ("hangup", None, hang0, 0.0) if hang0 is not None else ("muted", None, None, 0.0)
    cut = hang0 is not None and hang0 > t_un
    heard = float((p[int((t_un + 1) / F_): int((min(hang0 if cut else end, end) + 1) / F_)] > 0.5).sum() * F_)
    return ("unmute+hangup" if cut else "unmute"), t_un, hang0, heard
F_ = fs.F

if __name__ == "__main__":
    fs.simulate = simulate
    with open("policy_user.jsonl", "w") as out:
        for part in ("tune", "test"):
            st, res = fs.stats(part, **replay.RULE)
            th = sorted(r[2] for r in res.values() if r[0] == "hangup")
            print(f"{part}: {replay.row(st)} | hang-up p50/p90 {th[len(th)//2]:.2f}/{th[int(len(th)*.9)]:.2f}")
            for f, (a, tu, thg, heard) in sorted(res.items()):
                lab = fs.LAB[f]
                out.write(json.dumps({"file": f, "label": lab["label"], "sub": lab["sub"], "part": part,
                                      "checks": [{k: c[k] for k in ("t", "rule_says", "jev_choice", "jev_probs", "action")} for c in checks(f)],
                                      "final_action": a, "action_t": round(thg if a == "hangup" else tu, 2) if (tu or thg) is not None else None,
                                      "unmute_t": tu and round(tu, 2), "hangup_t": thg and round(thg, 2), "machine_heard_s": round(heard, 2)},
                                     ensure_ascii=False) + "\n")
