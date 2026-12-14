"""Run the user policy live-style on one recording with fresh Jev calls (feat_v2): timing unmute, local rule + Jev
every 0.5 s while t <= 5, hang up only when both say machine, unmute when they disagree. Never plays audio.
Usage: python3 one_call.py <file in ../../live_calls>"""
import json, sys
import numpy as np
import jev
from combo import rule, pm, H, UNTIL
from features import load, call_frames, feats, state
sys.path.insert(0, "../fast_unmute"); from rule import FastUnmute
f = sys.argv[1]; Q = json.load(open("prompts/feat_v2.json"))
a = load(f); fr = call_frames(a)
r = FastUnmute(); t_tim = next((round(r.t, 2) for x in fr["p"] if r.feed(x)), None)
rows, un, hu = [], t_tim, None
for n in np.arange(0.5, UNTIL + 1.01, 0.5):
    d = feats(fr, float(n), []); st = state(d); res = jev.ask(st, Q)
    p = res["answers"]["who_answered"]["probabilities"]; t = float(n) - 1
    rm, jm = bool(rule(d)), pm(p) >= H; ready = t + res["jev_ms"] / 1000
    act = "hangup" if rm and jm else "unmute" if rm != jm else None
    if act == "unmute" and (un is None or ready < un) and hu is None: un = ready
    if act == "hangup" and hu is None: hu = ready
    rows.append((t, rm, res["answers"]["who_answered"]["choice"], round(pm(p), 2), round(p["human"], 2), act, res["jev_ms"]))
print(f"timing-rule unmute at {t_tim}; final: unmute {un}, hang-up {hu} (re-mute+hang-up if after unmute)")
for x in rows: print(f"t {x[0]:+.1f}  rule {'MACHINE' if x[1] else 'not'}  jev {x[2]:<9} P(m) {x[3]:.2f} P(h) {x[4]:.2f}  -> {x[5] or '-'}  ({x[6]} ms)")
print("\nfirst-turn line at t=+2:", [l for l in state(feats(fr, 3.0, [])).splitlines() if l.startswith(("Speech segments", "First turn"))])
