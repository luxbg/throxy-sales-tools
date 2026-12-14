"""Decision parity: the same saved calls through the Python bridge's classes and through `automute-bridge replay`. Reads WAVs, plays
nothing, no network (verdicts are cached ones or a hash of the state text).
  python3 native/parity/parity.py --calls <folder with live_calls> hash [N]     N calls spread over all recordings (0 = all)
  python3 native/parity/parity.py --calls <live_calls> cached <research dir>    labelled calls, cached Jev verdicts
Compares, per call: every Jev state text, VAD probabilities, state log (times + reasons) and check records. Options: --dis any|rule_only"""
import argparse, collections, contextlib, hashlib, io, json, os, subprocess, sys, time, wave
from pathlib import Path
import numpy as np
ROOT = Path(__file__).resolve().parents[2]; sys.path.insert(0, str(ROOT))
import acoustic
from acoustic import Acoustic, FRAME, SR

ap = argparse.ArgumentParser()
ap.add_argument("mode", choices=["hash", "cached"]); ap.add_argument("arg", nargs="?"); ap.add_argument("--calls", required=True)
ap.add_argument("--dis", default="jev"); ap.add_argument("--bin", default=str(ROOT / "native/.build/release/automute-bridge"))
A = ap.parse_args()

def hash_probs(st):
    pm = hashlib.sha256(st.encode()).digest()[0] / 255
    return {"voicemail": pm, "human": 1 - pm}

class Jev:
    def __init__(self, rows): self.rows, self.states = rows, []
    def jev(self, st):
        self.states.append(st)
        if self.rows is None: return hash_probs(st), 300
        n = round(float(st.split(" s since")[0]) + 1, 2); n = n if n in self.rows else min(self.rows, key=lambda k: abs(k - n)); d = self.rows[n]
        return d["probs"], d["jev_ms"] + d["ms"] / n * 0.5

def py_replay(path, rows):  # tests/replay_acoustic.replay, keeping states + probabilities
    with wave.open(str(path)) as w: a = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32).reshape(-1, w.getnchannels())[:, 0] / 32768
    fr = [a[i:i + FRAME] for i in range(0, len(a) - FRAME + 1, FRAME)]
    jev = Jev(rows); x = Acoustic(jev, lambda m: None, sim=True, disagree=A.dis)
    x._check = lambda *a, chk=x._check: {**chk(*a), "feat_ms": 0}
    for y in fr[:31]: x.audio(y)
    x.dom({"connected": True, "name": "replay", "phone": "", "inbound": False})
    for y in fr[31:]: x.audio(y)
    c = x.call; end = len(a) / SR; n_end = round(end, 2)
    if rows and n_end in rows and n_end > c["n"] * 0.5 and n_end - 1 <= acoustic.UNTIL and c["state"] != "hangup":
        r = x._check(c, n_end, a, c["p"]); x.pending.append((n_end - 1 + (r["feat_ms"] + r["jev_ms"]) / 1000, r))
    for tt, r in sorted(x.pending, key=lambda z: z[0]): c["rule"].t = max(c["rule"].t, tt); x.result(r)
    return {"log": [list(e) for e in c["log"]], "checks": c["checks"], "states": jev.states, "p": c["p"]}

calls = Path(A.calls)
if A.mode == "cached":
    R = Path(A.arg); V = collections.defaultdict(dict)
    for d in map(json.loads, open(R / "jev_no_asr/verdicts_feat_v2.jsonl")): V[d["file"]][d["n"]] = d
    mid = set(json.load(open(R / "e2e/midcall_files.json")))
    files = [d["file"] for d in map(json.loads, open(R / "jev_no_asr/policy_user.jsonl")) if d["file"] not in mid and (calls / d["file"]).exists()]
    extra = ["--verdicts", str(R / "jev_no_asr/verdicts_feat_v2.jsonl")]
else:
    V, extra = None, []
    files = sorted(f.name for f in calls.glob("2*.wav")); n = int(A.arg or 300)
    if n and n < len(files): files = [files[i * len(files) // n] for i in range(n)]

t = time.time()
out = subprocess.run([A.bin, "--home", str(ROOT), "replay", "--probs", "--dis", A.dis, *extra, *(str(calls / f) for f in files)], capture_output=True, text=True, check=True).stdout
swift = {d["file"]: d for d in map(json.loads, (l for l in out.splitlines() if l.startswith("{")))}
print(f"swift replayed {len(swift)} calls in {time.time() - t:.0f} s")
tot = collections.Counter(); worst_p = 0.0; bad = []
for i, f in enumerate(files):
    if f not in swift: tot["missing"] += 1; continue
    with contextlib.redirect_stdout(io.StringIO()): p = py_replay(calls / f, V and V[f])
    s = swift[f]
    tot["calls"] += 1; tot["states"] += max(len(p["states"]), len(s["states"]))
    same_states = sum(a == b for a, b in zip(p["states"], s["states"])); tot["states_same"] += same_states
    worst_p = max([worst_p] + [abs(a - b) for a, b in zip(p["p"], s["p"])])
    ev = lambda r: [(round(e[0], 2), e[1], e[2]) for e in r["log"]]
    ck = lambda r: [(c["t"], c["at"], c["rule"], c["pm"], c["act"]) for c in r["checks"]]
    tot["log_same"] += ev(p) == ev(s); tot["checks_same"] += ck(p) == ck(s); tot["events"] += len(p["log"])
    tot["hangups"] += any(e[1] == "hangup" for e in p["log"]); tot["unmutes"] += any(e[1] == "unmuted" for e in p["log"])
    tot["final_same"] += (ev(p)[-1][1] if p["log"] else "muted") == (ev(s)[-1][1] if s["log"] else "muted")
    if ev(p) != ev(s) or same_states != len(p["states"]):
        d = next(((a, b) for a, b in zip(p["states"], s["states"]) if a != b), None)
        bad.append((f, ev(p), ev(s), d))
    if i % 100 == 99: print(f"  python {i + 1}/{len(files)}", flush=True)
n = tot["calls"]
print(f"{A.mode} / disagree={A.dis}: {n} calls ({tot['unmutes']} with unmute, {tot['hangups']} with hang-up), missing {tot['missing']}")
print(f"  state log identical (times + reasons): {tot['log_same']}/{n}; final action identical: {tot['final_same']}/{n}; check records identical: {tot['checks_same']}/{n}")
print(f"  Jev state text identical: {tot['states_same']}/{tot['states']}; worst VAD probability difference: {worst_p:.2e}")
for f, a, b, d in bad[:8]:
    print("DIFF", f[:15], "\n  py   ", a, "\n  swift", b)
    if d: print("  state lines:", [(x, y) for x, y in zip(d[0].split("\n"), d[1].split("\n")) if x != y])
