"""Every second n of each call, transcribe audio[0:n] with Qwen3-ASR hybrid (as live would).
Writes prefixes.jsonl. Run with ../asr_bench/.venv/bin/python prefixes.py"""
import json, sys, time, wave
from pathlib import Path
import numpy as np
HERE = Path(__file__).parent; A = HERE.parent
sys.path.insert(0, str(A / "asr_bench"))
from clips import country_lang, SR
from bench import Qwen3

MAX_S = 10
OURS = set(Qwen3.NAMES.values())
q = Qwen3()
def hybrid(a, cc):
    r = q(a)
    if r["lang"] in OURS or not r["text"] or not cc: return r
    return q(a, cc)  # auto LID drifted (e.g. Chinese on "Hello?"): force the phone country's language

out = HERE / "prefixes.jsonl"
done = {(d["file"], d["n"]) for d in map(json.loads, open(out))} if out.exists() else set()
q(np.zeros(SR, np.float32))  # warm
with open(out, "a") as fh:
    for lab in map(json.loads, open(A / "amd_eval/labels.jsonl")):
        with wave.open(str(A.parent / "live_calls" / lab["file"])) as w:
            a = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
        for n in range(1, min(MAX_S, int(np.ceil(len(a) / SR))) + 1):
            if (lab["file"], n) in done: continue
            t = time.perf_counter(); r = hybrid(a[: n * SR], country_lang(lab["file"]))
            fh.write(json.dumps({"file": lab["file"], "label": lab["label"], "sub": lab["sub"], "n": n, "text": r["text"],
                                 "lang": r["lang"], "ms": round((time.perf_counter() - t) * 1000)}, ensure_ascii=False) + "\n")
        fh.flush()
print("done")
