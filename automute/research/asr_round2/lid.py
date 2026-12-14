"""Restricted language ID: Whisper LID over a per-country candidate set, on truncated audio context (no 30 s padding).
Scores on speech clips of clean calls vs label language. Usage: ../asr_bench/.venv/bin/python lid.py [base|small|turbo]"""
import json, sys, time
import mlx.core as mx
import mlx_whisper.whisper as W
from mlx_whisper.audio import log_mel_spectrogram
from mlx_whisper.load_models import load_model
from mlx_whisper.tokenizer import get_tokenizer
from clips import CANDS, load_clips, load_wav

def enc_any_len(self, x):  # shortcut: slice the sinusoid table so short clips skip 30 s padding (fine for LID; not for decoding)
    x = W.nn.gelu(self.conv1(x)); x = W.nn.gelu(self.conv2(x))
    x = x + self._positional_embedding[: x.shape[1]]
    for b in self.blocks: x, _, _ = b(x)
    return self.ln_post(x)
W.AudioEncoder.__call__ = enc_any_len

REPO = {"base": "mlx-community/whisper-base-mlx", "small": "mlx-community/whisper-small-mlx", "turbo": "mlx-community/whisper-large-v3-turbo"}

class LID:
    def __init__(self, size):
        self.m = load_model(REPO[size], dtype=mx.float16)
        self.tok = get_tokenizer(True, num_languages=self.m.num_languages)
        self.ids = {l: self.tok.to_language_token(l) for l in set(sum(CANDS.values(), []))}
    def __call__(self, a, cc):
        n = max(len(a), 16000) // 160 * 160
        mel = log_mel_spectrogram(a[:n] if len(a) >= 16000 else __import__("numpy").pad(a, (0, n - len(a))), n_mels=self.m.dims.n_mels)
        mel = mel[: (mel.shape[0] // 2) * 2][None].astype(mx.float16)
        logits = self.m.logits(mx.array([[self.tok.sot]]), self.m.encoder(mel))[0, 0]
        lp = mx.softmax(logits[mx.array(list(self.ids.values()))], axis=-1).tolist()
        return dict(zip(self.ids, lp))  # prob over our language set

if __name__ == "__main__":
    size = sys.argv[1] if len(sys.argv) > 1 else "base"
    lid = LID(size)
    sp = [c for c in load_clips() if c["kind"] == "speech" and c["lang"]]
    for c in sp[:3]: lid(load_wav(c), c["cc_lang"])
    P, ms = {}, []
    for c in sp:
        t = time.perf_counter(); P[c["id"]] = lid(load_wav(c), c["cc_lang"]); ms.append((time.perf_counter() - t) * 1000)
    ms.sort(); n = len(sp)
    def pick(p, cc, thr):  # keep the phone-country language unless another candidate beats it with prob >= thr
        cands = CANDS.get(cc, ["en"]); best = max(cands, key=p.get)
        return best if best == cands[0] or p[best] >= thr else cands[0]
    print(size, f"n={n} phone-country={sum(c['cc_lang'] == c['lang'] for c in sp) / n:.1%} free={sum(max(P[c['id']], key=P[c['id']].get) == c['lang'] for c in sp) / n:.1%}",
          " ".join(f"thr{t}={sum(pick(P[c['id']], c['cc_lang'], t) == c['lang'] for c in sp) / n:.1%}" for t in (0, .5, .7, .8, .9, .95)),
          f"ms p50={ms[n // 2]:.0f} p95={ms[int(.95 * n)]:.0f}")
    json.dump(P, open(f"lid_{size}.json", "w"))
    # router map for every clip (speech, windows, noise) at the chosen threshold -> bench.py --lang router_<size>.json
    thr = 0.8
    route = {c["id"]: pick(lid(load_wav(c), c["cc_lang"]), c["cc_lang"], thr) for c in load_clips()}
    json.dump(route, open(f"router_{size}.json", "w"))
