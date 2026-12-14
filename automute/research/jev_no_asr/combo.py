"""Combine the local rule (>= 1.5 s speech, no 0.6 s pause yet) with Jev feat_v2 (P(machine) >= 0.5), no new Jev calls.
  and_same : both say machine at the same check
  and_ever : each has said machine at least once by this check
  or       : either (rule alone needs no Jev latency)
Same replay as replay.py (timing-rule unmute, hang-ups only while t <= 5 s, P(human) >= 0.9 fallback unmute).
Run: python3 combo.py"""
import json
import replay
H, UNTIL, L = 0.5, 5, 1.5
pm = lambda p: p["voicemail"] + p["call_screener"] + p["phone_menu"]
F = {(d["file"], d["n"]): d for d in map(json.loads, open("features.jsonl"))}
J = replay.load("verdicts_feat_v2.jsonl")

def rule(d): return (d["first_turn"] or 0) >= L and d["first_pause_ongoing"] or any(hz >= 500 for _, _, hz in d["tones"])

def verdicts(mode):
    V = {}
    for f, steps in J.items():
        r_ever = j_ever = False
        for n in sorted(steps):
            j = steps[n]; r = rule(F[(f, n)]); jm = pm(j["probs"]) >= H and n - 1 <= UNTIL
            r_ever |= r; j_ever |= jm
            m = {"and_same": r and jm, "and_ever": r_ever and j_ever, "or": r or jm}[mode]
            fast = mode == "or" and r  # rule fired: no need to wait for Jev
            V.setdefault(f, {})[n] = {**j, "jev_ms": 0 if fast else j["jev_ms"],
                                      "probs": {"voicemail": float(m), "human": j["probs"]["human"]}}
    return V

def run(V, part):
    replay.use(V, 0.5, UNTIL, 0.9)
    st, res = replay.fs.stats(part, **replay.RULE)
    th = sorted(r[2] for r in res.values() if r[0] == "hangup")
    return st, (th[len(th) // 2], th[int(len(th) * .9)]) if th else (None, None)

if __name__ == "__main__":
    print("mode | part | humans hung | human unmute p50/p90 | mac hung muted | kept muted | heard (re-muted) | heard s | hang-up p50/p90")
    for mode in ("jev_only", "rule_only", "and_same", "and_ever", "or"):
        V = J if mode == "jev_only" else verdicts(mode) if mode != "rule_only" else None
        if mode == "rule_only":  # rule alone, with Jev's P(human) fallback kept for a fair unmute comparison
            V = {f: {n: {**j, "jev_ms": 0, "probs": {"voicemail": float(rule(F[(f, n)])), "human": j["probs"]["human"]}}
                     for n, j in s.items()} for f, s in J.items()}
        for part in ("tune", "test"):
            st, (p50, p90) = run(V, part)
            print(f"{mode} | {part} | {st['hum_hung']} | {st['p50']}/{st['p90']} | {st['mac_hung_before']} | {st['mac_muted']} | "
                  f"{st['talk_heard']} ({st['talk_heard_then_cut']}) | {st['heard_s']} | {p50 and round(p50, 2)}/{p90 and round(p90, 2)}")
