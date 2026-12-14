"""No-Jev baseline on the same features: hang up when the first turn has >= L s of speech with no pause >= 0.6 s yet
(or a >= 500 Hz pure tone). Same replay clock (local compute only, no API). Run: python3 rule_only.py"""
import json
import replay
def verdicts(L, tone=True):
    V = {}
    for d in map(json.loads, open("features.jsonl")):
        m = (d["first_turn"] or 0) >= L and d["first_pause_ongoing"] or tone and any(hz >= 500 for _, _, hz in d["tones"])
        V.setdefault(d["file"], {})[d["n"]] = {**d, "jev_ms": 0, "probs": {"voicemail": float(m), "human": 0.0}}
    return V
if __name__ == "__main__":
    for L in (1.0, 1.2, 1.5, 1.8, 2.0, 2.5):
        replay.use(verdicts(L), 0.5, 5, 1.01)
        for part in ("tune", "test"):
            st, res = replay.fs.stats(part, **replay.RULE)
            th = sorted(r[2] for r in res.values() if r[0] == "hangup")
            print(f"L {L} {part}: {replay.row(st)} | hang-up p50 {th[len(th)//2]:.2f}")
