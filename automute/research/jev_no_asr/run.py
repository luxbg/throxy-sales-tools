"""Ask Jev on every checkpoint. Run: python3 run.py <prompt name> [state builder name] [limit]
Writes verdicts_<prompt>[_<builder>].jsonl (resumable). Builders live in states.py (default: features text)."""
import json, os, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import jev, states
P = sys.argv[1]; B = sys.argv[2] if len(sys.argv) > 2 else "text"
Q = json.load(open(f"prompts/{P}.json")); build = getattr(states, B)
out = Path(f"verdicts_{P}{'' if B == 'text' else '_' + B}.jsonl")
done = {(d["file"], d["n"]) for d in map(json.loads, open(out)) if "probs" in d} if out.exists() else set()
todo = [d for d in map(json.loads, open("features.jsonl")) if (d["file"], d["n"]) not in done and d["n"] <= states.NMAX and os.environ.get("PART", d["part"]) == d["part"]]
todo = todo[: int(sys.argv[3])] if len(sys.argv) > 3 else todo

def one(d):
    st, assets, model = build(d)
    r = jev.ask(st, Q, assets, model)
    keep = {k: d[k] for k in ("file", "label", "sub", "part", "n", "t", "ms")}
    if "error" in r: return {**keep, "error": r["error"]}
    a = r["answers"]["who_answered"]
    return {**keep, "choice": a["choice"], "probs": a["probabilities"], "jev_ms": r["jev_ms"], "tok": r["tok"]}

with open(out, "a") as fh, ThreadPoolExecutor(8) as ex:
    tok = 0
    for v in ex.map(one, todo):
        fh.write(json.dumps(v) + "\n"); fh.flush(); tok += v.get("tok") or 0
        if "error" in v: print(v["file"], v["n"], v["error"][:200])
print(f"{len(todo)} checks, {tok} tokens, ${tok * jev.PRICE:.4f}")
