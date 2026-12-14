"""Step 1: every second n (1..10), Qwen3-ASR forced to the phone-country language on audio[0:n] -> asr.jsonl.
Same fields as jev_sim/prefixes.jsonl so jev.py can read it."""
import json, sys, time, wave
from pathlib import Path
import numpy as np
HERE = Path(__file__).parent; A = HERE.parent
sys.path.insert(0, str(A / "asr_bench"))
from clips import country_lang, SR
from bench import Qwen3
q = Qwen3(); q(np.zeros(SR, np.float32))
LAB = [d for d in map(json.loads, open(A / "amd_eval/labels.jsonl")) if d["label"] in ("human", "machine") and not d["ann"]]
with open(HERE / "asr.jsonl", "w") as fh:
    for lab in LAB:
        with wave.open(str(A.parent / "live_calls" / lab["file"])) as w:
            a = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
        for n in range(1, min(10, int(np.ceil(len(a) / SR))) + 1):
            t = time.perf_counter(); r = q(a[: n * SR], country_lang(lab["file"]))
            fh.write(json.dumps({"file": lab["file"], "label": lab["label"], "sub": lab["sub"], "n": n, "text": r["text"],
                                 "lang": r["lang"], "ms": round((time.perf_counter() - t) * 1000)}, ensure_ascii=False) + "\n")
print("done", len(LAB))
