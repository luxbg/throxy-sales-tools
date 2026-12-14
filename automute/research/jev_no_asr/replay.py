"""Replay with fast_unmute's simulator (timing-rule unmute, same clock), swapping Jev v8-on-ASR for no-ASR verdicts.
Hang up / re-mute when P(vm+screener+menu) >= H at a checkpoint with t <= UNTIL; ready at t + local ms + Jev ms.
Run: python3 replay.py <verdicts file> [H UNTIL [U]]   (U: P(human) fallback unmute after the timing rule window; 1.01 = off)   (no H: sweep on tune, then test at the best 0-human row)"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent / "fast_unmute"))
import sim as fs
RULE = dict(thr=0.7, gap=0.8, smax=0.8, tsil=0.8, tmax=3.0)
BASE_EVENTS = fs.v8_events

def load(path):
    V = {}
    for d in map(json.loads, open(path)):
        if d.get("probs"): V.setdefault(d["file"], {})[d["n"]] = d
    return V

def use(V, H, until, U=0.7):
    def events(f):
        out = []
        for n, d in sorted(V.get(f, {}).items()):
            p = d["probs"]; t = n - 1
            ready = t + (d["ms"] / n * 0.5 + d["jev_ms"]) / 1000  # streaming compute ~ last 0.5 s of audio
            pm = p.get("voicemail", 0) + p.get("call_screener", 0) + p.get("phone_menu", 0)
            a = "hangup" if pm >= H and t <= until else "unmute" if p.get("human", 0) >= U else None
            out.append((ready, n, a))
        return out
    fs.v8_events = events

def row(st): return (f"hum_hung {st['hum_hung']} never {st['hum_never']} p50 {st['p50']} p90 {st['p90']} | mac hung muted {st['mac_hung_before']}"
                     f" kept-muted {st['mac_muted']} heard {st['talk_heard']} (re-muted {st['talk_heard_then_cut']}) {st['heard_s']} s | of {st['n_m']}")
def caught(st): return st["mac_hung_before"] + st["mac_muted"] + st["talk_heard_then_cut"]

if __name__ == "__main__":
    V = load(sys.argv[1])
    if len(sys.argv) > 2:
        use(V, float(sys.argv[2]), float(sys.argv[3]), float(sys.argv[4]) if len(sys.argv) > 4 else 0.7)
        for part in ("tune", "test"):
            st, res = fs.stats(part, **RULE)
            th = sorted(r[2] for f, r in res.items() if r[0] == "hangup")
            print(part, row(st), "caught", caught(st), f"| hang-up t p50 {th[len(th) // 2]:.2f} p90 {th[int(len(th) * .9)]:.2f} s" if th else "")
    else:
        best = None
        for until in (1.5, 2, 3, 5, 10):
            for H in (0.5, 0.6, 0.7, 0.8, 0.9, 0.95):
                use(V, H, until); st, _ = fs.stats("tune", **RULE)
                print(f"H {H} until {until}: {row(st)} caught {caught(st)}")
                if st["hum_hung"] == 0 and (best is None or caught(st) > best[0]): best = (caught(st), H, until)
        print("best tune", best); use(V, best[1], best[2]); st, _ = fs.stats("test", **RULE); print("test", row(st), "caught", caught(st))
