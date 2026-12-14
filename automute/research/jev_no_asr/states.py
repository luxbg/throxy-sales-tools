"""State builders: checkpoint row -> (state, assets, model)."""
import base64, os, uuid
from pathlib import Path
import numpy as np
NMAX = float(os.environ.get("NMAX", 11.0))
def text(d): return d["state"], None, "jev-1.14.0"
def text_noai(d):  # same without the AIAMD line
    return "\n".join(l for l in d["state"].split("\n") if "answering-machine model" not in l), None, "jev-1.14.0"

_VAD = None
def _img(d, kind, extra=""):
    global _VAD
    from images import render
    if _VAD is None: _VAD = np.load(Path(__file__).parent.parent / "fast_unmute/vad.npz")
    k = str(uuid.uuid4())
    png = render(d["file"], d["n"], kind, _VAD[d["file"]] if kind == "melvad" else None)
    return (f"{d['t']:.1f} s since pickup. Audio image: {k}" + extra,
            {k: {"type": "image", "format": "png", "data_base64": base64.b64encode(png).decode()}}, "jev-1.14.0")
def img_mel(d): return _img(d, "mel")
def img_melvad(d): return _img(d, "melvad")
def img_wave(d): return _img(d, "wave")
def img_mel_text(d): return _img(d, "mel", "\n" + d["state"])  # image + the feature text

_TAGS = None
def text_tags(d):  # v2 feature text + AST sound-event tags of windows ending by now
    global _TAGS
    import json
    if _TAGS is None: _TAGS = {r["file"]: r["win"] for r in map(json.loads, open(Path(__file__).parent / "tags.jsonl"))}
    w = [x for x in _TAGS.get(d["file"], []) if x[1] <= d["t"] + 1e-6]
    line = "; ".join(f"{a:+.1f}..{b:+.1f}: " + ", ".join(f"{k} {v}" for k, v in sorted(t.items(), key=lambda kv: -kv[1])[:4]) for a, b, t in w[-6:])
    return d["state"] + "\nSound tags: " + (line or "none yet") + ".", None, "jev-1.14.0"

_PH = None
def text_phon(d):  # v2 feature text + IPA phoneme string so far
    global _PH
    import json
    if _PH is None: _PH = {(r["file"], r["n"]): r["ipa"] for r in map(json.loads, open(Path(__file__).parent / "phonemes.jsonl"))}
    return d["state"] + "\nPhonemes so far (IPA, language-agnostic recognizer, noisy): " + (_PH.get((d["file"], d["n"])) or "(none)"), None, "jev-1.14.0"
