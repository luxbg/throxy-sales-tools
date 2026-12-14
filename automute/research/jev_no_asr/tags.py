"""AudioSet event tags (AST, MIT/ast-finetuned-audioset-10-10-0.4593) per 1 s window, hop 0.5 s, file 0..6 s.
Writes tags.jsonl: {file, ms_per_window, win: [[start_t, end_t, {tag: p}]]} with t relative to pickup.
Run: ../asr_bench/.venv/bin/python tags.py   (torch + transformers live in that venv)"""
import json, time, wave
from pathlib import Path
import numpy as np, torch
from transformers import ASTFeatureExtractor, ASTForAudioClassification
A = Path(__file__).parent.parent; SR = 16000
KEEP = ["Speech", "Male speech, man speaking", "Female speech, woman speaking", "Music", "Beep, bleep", "Sine wave", "Ringtone",
        "Telephone", "Telephone bell ringing", "Dial tone", "Busy signal", "Silence", "Static", "White noise", "Hum",
        "Narration, monologue", "Conversation", "Synthetic singing", "Speech synthesizer", "Electronic music", "Inside, small room"]
M = "MIT/ast-finetuned-audioset-10-10-0.4593"
fe, model = ASTFeatureExtractor.from_pretrained(M), ASTForAudioClassification.from_pretrained(M).eval()
ids = {k: model.config.label2id[k] for k in KEEP if k in model.config.label2id}

def load(f):
    with wave.open(str(A.parent / "live_calls" / f)) as w: return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768

if __name__ == "__main__":
    files = sorted({json.loads(l)["file"] for l in open(Path(__file__).parent / "features.jsonl")})
    with open(Path(__file__).parent / "tags.jsonl", "w") as out:
        for f in files:
            a = load(f)[: 6 * SR]; starts = np.arange(0, max(len(a) - SR // 2, 1), SR // 2)
            chunks = [a[s: s + SR] for s in starts]
            t0 = time.perf_counter()
            with torch.no_grad():
                p = torch.sigmoid(model(**fe(chunks, sampling_rate=SR, return_tensors="pt")).logits).numpy()
            ms = (time.perf_counter() - t0) * 1000 / len(chunks)
            win = [[round(s / SR - 1, 2), round(min(s + SR, len(a)) / SR - 1, 2), {k: round(float(p[i, j]), 2) for k, j in ids.items() if p[i, j] >= 0.1}]
                   for i, s in enumerate(starts)]
            out.write(json.dumps({"file": f, "ms_per_window": round(ms, 1), "win": win}) + "\n")
    print("ok")
