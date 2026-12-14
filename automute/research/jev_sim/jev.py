"""Send each prefix transcript to TypeSafe Jev; writes verdicts.jsonl (resumable).
Key from ../../.env (TYPESAFE_API_KEY). Run: jev.py <prompt version, e.g. v2> [limit]"""
import json, os, ssl, sys, time, urllib.request
import certifi
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
HERE = Path(__file__).parent
KEY = next(l.split("=", 1)[1].strip() for l in open(HERE.parent.parent / ".env") if l.startswith("TYPESAFE_API_KEY="))
CTX = ssl.create_default_context(cafile=certifi.where())
URL, MODEL = "https://api.typesafe.ai/v1/systemone", "jev-1.13.0"

V = sys.argv[1] if len(sys.argv) > 1 else "v1"
QUESTIONS = json.load(open(HERE / f"prompts/{V}.json"))

def ask(p):
    state = (f"{p['n']} s since pickup. Transcript so far: {p['text'] or '(silence)'}" if V in ("v1", "v2") else
             "\n".join(f"{k} s: {HIST[p['file']][k] or '(silence)'}" for k in sorted(HIST[p['file']]) if k <= p["n"]))
    body = {"model": MODEL, "state": state, "questions": QUESTIONS}
    req = urllib.request.Request(URL, json.dumps(body).encode(), {"Authorization": f"Bearer {KEY}", "Content-Type": "application/json"})
    for attempt in range(4):
        try:
            t = time.perf_counter()
            r = json.load(urllib.request.urlopen(req, timeout=20, context=CTX))
            a = r["answers"]["who_answered"]
            return {**p, "choice": a["choice"], "conf": a.get("confidence"), "probs": a.get("probabilities"),
                    "jev_ms": round((time.perf_counter() - t) * 1000), "tok": r.get("usage", {}).get("input_tokens")}
        except Exception as e:
            err = e; time.sleep(2 ** attempt)
    return {**p, "error": str(err)}

PREF = Path(os.environ.get("JEV_IN", HERE / "prefixes.jsonl"))  # e2e/ passes its own transcripts
HIST = {}
for _p in map(json.loads, open(PREF)): HIST.setdefault(_p["file"], {})[_p["n"]] = _p["text"]

if __name__ == "__main__":
    out = Path(os.environ.get("JEV_OUT", HERE / f"verdicts_{V}.jsonl"))
    done = {(d["file"], d["n"]) for d in map(json.loads, open(out)) if "choice" in d} if out.exists() else set()
    todo = [p for p in map(json.loads, open(PREF)) if (p["file"], p["n"]) not in done]
    todo = todo[: int(sys.argv[2])] if len(sys.argv) > 2 else todo
    with open(out, "a") as fh, ThreadPoolExecutor(8) as ex:
        for v in ex.map(ask, todo):
            fh.write(json.dumps(v, ensure_ascii=False) + "\n"); fh.flush()
            if "error" in v: print(v["file"], v["n"], v["error"])
