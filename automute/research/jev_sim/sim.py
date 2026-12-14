"""Policy sweep on verdicts_<v>.jsonl, split into tune/test (split.json).
Per second n, first match locks the call:
  hang up  if P(vm)+P(screener)+P(menu) >= H
  unmute   if P(human) >= U for C consecutive seconds
  unmute   if transcript empty at n >= T (silent human)
  unmute   if S and n >= T and text non-empty and unchanged for S s (Qwen3 repeating a hallucination over silence)
  else muted. Muted at call end = not heard.
Run: sim.py <v> [H U T S C [test]]  -> sweep table, or one setting + mistakes."""
import json, collections, sys
from pathlib import Path
HERE = Path(__file__).parent
labels = {d["file"]: d for d in map(json.loads, open(HERE.parent / "amd_eval/labels.jsonl"))}
split = json.load(open(HERE / "split.json"))
CALLS_PER_DAY, USD_PER_TOK = 527, 0.042e-6

def load(v):
    calls = collections.defaultdict(dict)
    for d in map(json.loads, open(HERE / f"verdicts_{v}.jsonl")):
        if d.get("probs") and d["file"] in split: calls[d["file"]][d["n"]] = d
    return calls

def run(steps, H, U, T, S=0, C=1):
    for n in sorted(steps):
        p = steps[n]["probs"]; t = steps[n]["text"].strip()
        if p.get("voicemail", 0) + p.get("call_screener", 0) + p.get("phone_menu", 0) >= H: return "hangup", n
        if all(steps.get(k, {}).get("probs", {}).get("human", 0) >= U for k in range(n - C + 1, n + 1)): return "unmute", n
        if n >= T and not t: return "unmute", n
        if S and n >= T and t and all(steps.get(k, {}).get("text", "").strip() == t for k in range(n - S, n)): return "unmute", n
    return "muted", None

def tok(d):  # v1-v3 have no usage logged: measured 997 for v3 with a 1-line state, ~4 chars/token for the rest
    return d.get("tok") or 990 + len(d["text"]) * d["n"] // 4

def stats(calls, part, H, U, T, S=0, C=1):
    fs = [f for f in calls if split[f] == part]
    hum = [f for f in fs if labels[f]["label"] == "human"]; mac = [f for f in fs if labels[f]["label"] == "machine"]
    talk = [f for f in mac if labels[f]["sub"] != "silence"]
    R = {f: run(calls[f], H, U, T, S, C) for f in fs}
    c = lambda L, a: sum(R[f][0] == a for f in L)
    secs = sorted(R[f][1] for f in hum if R[f][0] == "unmute")
    q = lambda x: secs[min(len(secs) - 1, int(len(secs) * x))] if secs else "-"
    checks = [d for f in fs for n, d in calls[f].items() if R[f][1] is None or n <= R[f][1]]
    tpc = sum(map(tok, checks)) / len(checks)
    usd_day = sum(map(tok, checks)) / len(fs) * CALLS_PER_DAY * USD_PER_TOK
    return dict(n_h=len(hum), n_m=len(mac), hh=c(hum, "hangup"), hm=c(hum, "muted"), p50=q(.5), p90=q(.9),
                mh=c(mac, "hangup"), mu=c(mac, "unmute"), mm=c(mac, "muted"), tu=c(talk, "unmute"), tpc=round(tpc), usd=usd_day), R

def mistakes(calls, R, part):
    for f, (a, n) in R.items():
        lab = labels[f]["label"]
        if (lab == "human" and a != "unmute") or (lab == "machine" and a == "unmute" and labels[f]["sub"] != "silence"):
            s = calls[f]; tl = " | ".join(f"{k}:{s[k]['text']}" for k in sorted(s) if k <= (n or max(s)))
            pr = s[n or max(s)]["probs"]
            print(f"- {part} {lab}/{labels[f]['sub']} → {a}@{n} {f[9:15]}: {tl[:300]}  {pr}")

if __name__ == "__main__":
    v = sys.argv[1]; calls = load(v)
    if len(sys.argv) > 2:
        H, U, T, S, C = float(sys.argv[2]), float(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5]), int(sys.argv[6])
        for part in ("tune", "test")[: 2 if len(sys.argv) > 7 else 1]:  # pass a 7th arg to also show held-out
            st, R = stats(calls, part, H, U, T, S, C); print(part, st); mistakes(calls, R, part)
        sys.exit()
    print("| H | U | T | S | C | hum hung | hum never | p50 | p90 | mac hung | mac heard (talking) | mac muted | tok/check | $/day |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for H in (0.5, 0.6, 0.7, 0.8, 0.9):
        for U in (0.5, 0.6, 0.7, 0.8):
            for T in (2, 3):
                for S, C in ((0, 1), (2, 1), (3, 1), (2, 2), (3, 2)):
                    st, _ = stats(calls, "tune", H, U, T, S, C)
                    if st["hh"] == 0:
                        print(f"| {H} | {U} | {T} | {S} | {C} | {st['hh']} | {st['hm']} | {st['p50']} | {st['p90']} | {st['mh']} | {st['mu']} ({st['tu']}) | {st['mm']} | {st['tpc']} | {st['usd']:.3f} |")
