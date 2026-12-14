"""Kyutai STT 1B en/fr (moshi_mlx, 80 ms frames, ~0.5 s built-in text delay) streamed over the same clip windows as stream.py.
Only clips whose phone country is en/fr (the model knows no other language) plus their noise clips. Window is followed by
1 s of silence fed in real time (the model needs it to emit its last 0.5 s). Same output schema and simulated real time.
Usage: .venv-kyutai/bin/python kyutai_stream.py <wins dir>   -> out_stream/kyutai_1b_enfr/"""
import json, resource, sys, time, wave
from pathlib import Path
import numpy as np
import mlx.core as mx, mlx.nn as nn, sentencepiece
from huggingface_hub import hf_hub_download
from moshi_mlx import models, utils

W, REPO = Path(sys.argv[1]), "kyutai/stt-1b-en_fr-mlx"
t0 = time.perf_counter()
cfg = json.load(open(hf_hub_download(REPO, "config.json")))
mimi_w, lm_w, tok = (hf_hub_download(REPO, cfg[k]) for k in ("mimi_name", "moshi_name", "tokenizer_name")) if "moshi_name" in cfg else \
    (hf_hub_download(REPO, cfg["mimi_name"]), hf_hub_download(REPO, "model.safetensors"), hf_hub_download(REPO, cfg["tokenizer_name"]))
lm_cfg = models.LmConfig.from_config_dict(cfg); model = models.Lm(lm_cfg); model.set_dtype(mx.bfloat16)
if lm_w.endswith(".q4.safetensors"): nn.quantize(model, bits=4, group_size=32)
elif lm_w.endswith(".q8.safetensors"): nn.quantize(model, bits=8, group_size=64)
model.load_weights(lm_w, strict=True)
tok = sentencepiece.SentencePieceProcessor(tok)
mimi = models.mimi.Mimi(models.mimi_202407(32)); mimi.load_pytorch_weights(str(mimi_w), strict=True)
model.warmup(); load_s = time.perf_counter() - t0

def run(x24):
    for c in model.transformer_cache: c.reset()
    mimi.reset_all()
    gen = models.LmGen(model=model, max_steps=4096, text_sampler=utils.Sampler(top_k=25, temp=0), audio_sampler=utils.Sampler(top_k=250, temp=0.8), check=False)
    x = mx.array(np.concatenate([x24, np.zeros(24000, np.float32)]))[None]
    text, out = "", []
    for i in range(0, x.shape[-1] // 1920 * 1920, 1920):
        t = time.perf_counter()
        tk = gen.step(mimi.encode_step(x[:, None, i:i + 1920]).transpose(0, 2, 1)[0])[0].item()
        if tk not in (0, 3): text += tok.id_to_piece(tk).replace("▁", " ")
        out.append(((i + 1920) / 24000, (time.perf_counter() - t) * 1000, text.strip()))
    return out

rows = [json.loads(l) for l in open(W / "wins.jsonl")]
rows = [r for r in rows if r["cc"] in ("en", "fr")]
out_dir = Path(__file__).parent / "out_stream" / (sys.argv[2] if len(sys.argv) > 2 else "kyutai_1b_enfr"); out_dir.mkdir(parents=True, exist_ok=True)
all_ms = []
with open(out_dir / "results.jsonl", "w") as fh:
    for n, r in enumerate(rows):
        with wave.open(str(W / f"{r['id']}.wav")) as w: x = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
        x24 = np.interp(np.arange(int(len(x) * 1.5)) / 1.5, np.arange(len(x)), x).astype(np.float32)  # shortcut: linear 16->24 kHz, fine for 8 kHz phone audio
        if n == 0: run(x24)  # warm
        ev, ready = [], 0.0
        for arrive, ms, text in run(x24):
            ready = max(arrive, ready) + ms / 1000; ev.append([round(ready - r["off"], 3), round(ms, 1), text]); all_ms.append(ms)
        fh.write(json.dumps({"id": r["id"], "text": ev[-1][2], "lang": None, "events": ev}, ensure_ascii=False) + "\n"); fh.flush()
q = np.percentile(all_ms, [50, 95])
meta = {"engine": "kyutai_1b_enfr", "repo": REPO, "chunk_ms": 80, "load_s": round(load_s, 1), "step_ms_p50": round(float(q[0]), 1),
        "step_ms_p95": round(float(q[1]), 1), "peak_rss_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 2**20,
        "mlx_peak_mb": mx.get_peak_memory() // 2**20, "note": "en/fr phone-country clips only"}
json.dump(meta, open(out_dir / "meta.json", "w"), indent=1); print(meta)
