"""Transcribe the audio up to every early pause event (speech so far <= 1.2 s, then >= 0.4 s silence, t <= 3 s)
with several ASR setups -> asr_events.jsonl. Used by sim.py's text gate (greeting + short pause).
Run: ../asr_bench/.venv/bin/python asr_gate.py"""
import json, sys, time
from pathlib import Path
import numpy as np
HERE = Path(__file__).parent; R = HERE.parent
sys.path.insert(0, str(R / "asr_bench"))
from clips import country_lang, read, SR
from bench import Qwen3, Parakeet, Turbo
import mlx_whisper
F, THR, GAP, SMAX, TMAX = 0.032, 0.7, 0.4, 1.2, 3.0
LAB = {d["file"]: d for d in map(json.loads, open(R / "amd_eval/labels.jsonl")) if d["label"] in ("human", "machine") and not d["ann"]}
VAD = np.load(HERE / "vad.npz")

def events(p):
    out, tot, sil, fired = [], 0.0, 0.0, False
    for i, s in enumerate(p > THR):
        t = (i + 1) * F - 1
        if t > TMAX or tot > SMAX: break
        if s: tot += F; sil = 0.0; fired = False
        else: sil += F
        if tot > 0 and sil >= GAP and not fired: out.append(round(t, 3)); fired = True
    return out

class Small(Turbo): repo = "mlx-community/whisper-small-mlx"
def whisper(repo):
    return lambda a, cc: {"text": mlx_whisper.transcribe(a, path_or_hf_repo=repo, language=cc, condition_on_previous_text=False,
                                                         temperature=0.0, verbose=None)["text"].strip(), "lang": cc}
q, pk = Qwen3(), Parakeet()
def qhyb(a, cc):
    r = q(a)
    return r if r["lang"] in set(Qwen3.NAMES.values()) or not r["text"] or not cc else q(a, cc)
ENG = {"qwen3_hybrid": qhyb, "qwen3_forced": lambda a, cc: q(a, cc), "parakeet": lambda a, cc: pk(a),
       "turbo_forced": whisper(Turbo.repo), "small_forced": whisper(Small.repo)}
EV = {f: events(VAD[f].astype(np.float32)) for f in LAB}
AUD = {f: read(R.parent / "live_calls" / f).astype(np.float32) / 32768 for f in LAB if EV[f]}
rows = {(f, t): {"file": f, "label": LAB[f]["label"], "sub": LAB[f]["sub"], "t": t, "cc": country_lang(f)} for f in EV for t in EV[f]}
for name, e in ENG.items():  # one engine per pass: mlx_whisper keeps only one model cached
    e(np.zeros(SR, np.float32), "en")  # warm
    for (f, t), row in rows.items():
        t0 = time.perf_counter(); r = e(AUD[f][: int((t + 1) * SR)], row["cc"])
        row[name] = r["text"]; row[name + "_ms"] = round((time.perf_counter() - t0) * 1000)
    print(name, "done", flush=True)
with open(HERE / "asr_events.jsonl", "w") as fh:
    for row in rows.values(): fh.write(json.dumps(row, ensure_ascii=False) + "\n")
print("done")
