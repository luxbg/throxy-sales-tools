"""Whisper large-v3: fp16 vs 8-bit vs 4-bit. Speed on the lat.py sets (30 x 1-3 s, 10 x 10 s) and CER on the
reference subset (language forced to the reference language). Usage: ../asr_bench/.venv/bin/python quant.py -> quant.json"""
import json, time
from clips import ROOT, load_clips, load_wav
from bench import Whisper
from lat import sets
from score import err

REPOS = {"v3 fp16": "mlx-community/whisper-large-v3-mlx", "v3 8-bit": "mlx-community/whisper-large-v3-mlx-8bit",
         "v3 4-bit": "mlx-community/whisper-large-v3-mlx-4bit", "turbo 4-bit": "mlx-community/whisper-large-v3-turbo-4bit"}
clips = {c["id"]: c for c in load_clips()}
ref = [r for r in map(json.loads, open(ROOT / "reference.jsonl")) if r["text"]]
short, long_ = sets()
p = lambda v, x: round(sorted(v)[min(len(v) - 1, int(x * len(v)))])
out = {}
for name, repo in REPOS.items():
    try:
        eng = Whisper(repo)
        for a, l in short[:3]: eng(a, l)  # load + warm
        def ms(s):
            r = []
            for a, l in s:
                t = time.perf_counter(); eng(a, l); r.append((time.perf_counter() - t) * 1000)
            return r
        S, L = ms(short), ms(long_)
        cer = [err(eng(load_wav(clips[r["id"]]), r["lang"])["text"], r["text"], "c") for r in ref]
        cer = [x for x in cer if x is not None]
        out[name] = {"short_p50": p(S, .5), "short_p95": p(S, .95), "long_p50": p(L, .5), "long_p95": p(L, .95),
                     "cer_mean": round(sum(cer) / len(cer), 3), "n_ref": len(cer)}
    except Exception as e:
        out[name] = {"error": str(e)[:200]}
    print(name, out[name], flush=True)
json.dump(out, open(ROOT / "quant.json", "w"), indent=1)
