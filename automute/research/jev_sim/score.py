"""Simulate the per-second policy on verdicts.jsonl vs labels; print a threshold table.
Each second n: P(machine) = voicemail + call_screener + phone_menu.
  hang up   if P(machine) >= H
  unmute    if P(human) >= U, or choice == unclear when unclear_unmutes
  otherwise stay muted; first hang-up/unmute locks the call. Still muted at call end = never heard."""
import json, collections, sys
from pathlib import Path
HERE = Path(__file__).parent
labels = {d["file"]: d for d in map(json.loads, open(HERE.parent / "amd_eval/labels.jsonl"))}
calls = collections.defaultdict(dict)
for v in map(json.loads, open(HERE / f"verdicts_{sys.argv[1] if len(sys.argv) > 1 else 'v1'}.jsonl")):
    if "probs" in v and v["probs"]: calls[v["file"]][v["n"]] = v
# same scored set as the AMD eval: no dialer-announcement calls, no unsure labels
calls = {f: s for f, s in calls.items() if labels[f]["label"] in ("human", "machine") and not labels[f]["ann"]}

def run(steps, H, U, unclear_unmutes, T=99):
    for n in sorted(steps):
        if n > T: return "unmute", T  # still unsure after T s: let it through
        p = steps[n]["probs"]; pm = p.get("voicemail", 0) + p.get("call_screener", 0) + p.get("phone_menu", 0)
        if pm >= H: return "hangup", n
        if p.get("human", 0) >= U or (unclear_unmutes and steps[n]["choice"] == "unclear"): return "unmute", n
    return "muted", None

def table(unclear_unmutes, T=99):
    hum = [f for f in calls if labels[f]["label"] == "human"]; mac = [f for f in calls if labels[f]["label"] == "machine"]
    print(f"\n### unclear {'UNMUTES' if unclear_unmutes else 'stays muted'}, unmute anyway after {T} s  ({len(hum)} humans, {len(mac)} machines)")
    print("| hang-up P(machine)≥ | unmute P(human)≥ | humans hung up | humans left muted | human unmute s p50 | machines hung up | machines heard | machines kept muted |")
    print("|---|---|---|---|---|---|---|---|")
    for H in (0.6, 0.7, 0.8, 0.9, 0.95):
        for U in (0.3, 0.5, 0.7):
            h = [run(calls[f], H, U, unclear_unmutes, T) for f in hum]; m = [run(calls[f], H, U, unclear_unmutes, T) for f in mac]
            c = lambda r, a: sum(x[0] == a for x in r)
            secs = sorted(n for a, n in h if a == "unmute")
            print(f"| {H} | {U} | **{c(h,'hangup')}** | {c(h,'muted')} | {secs[len(secs)//2] if secs else '-'} | "
                  f"{c(m,'hangup')} | {c(m,'unmute')} | {c(m,'muted')} |")

def errors(H, U, unclear_unmutes):
    print(f"\n### mistakes at H={H}, U={U}, unclear {'unmutes' if unclear_unmutes else 'muted'}")
    for f, s in calls.items():
        a, n = run(s, H, U, unclear_unmutes); lab = labels[f]["label"]
        if (lab == "human" and a == "hangup") or (lab == "machine" and a == "unmute") or (lab == "human" and a == "muted"):
            print(f"- {lab} → {a} @{n}s {f[16:-4]}: {s[n or max(s)]['text'][:90]!r} {s[n or max(s)]['probs']}")

if __name__ == "__main__":
    ms = sorted(v["jev_ms"] for s in calls.values() for v in s.values())
    print(f"Jev latency p50 {ms[len(ms)//2]} ms, p95 {ms[int(len(ms)*.95)]} ms, n={len(ms)}")
    table(True)
    for T in (3, 4, 5, 99): table(False, T)
    errors(0.8, 0.5, False)
