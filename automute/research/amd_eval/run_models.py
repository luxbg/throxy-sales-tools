"""Run one AMD model streaming-style over today's calls -> scores/<model>.jsonl.
Each line: {file, steps: [[t_audio_end_s, p_machine], ...], ms: [cpu ms per step]}; t is seconds from file start.
Usage: .venv/bin/python -I run_models.py <model>   (models: see MODELS)"""
import glob, json, os, sys, time
import numpy as np, soundfile as sf

HERE = os.path.dirname(os.path.abspath(__file__))
M = os.path.join(HERE, "models")
SR = 16000
GROW = [1, 2, 3, 5]  # growing windows (s after speech onset) for models without their own streaming

def onsets(masked=False):
    """Speech onset per file = start of first VAD utterance (transcribe.py), else None (no speech).
    masked: for calls whose first utterance is the dialer announcement, onset = next utterance -> {file: (onset, mask span)}"""
    ann = {d["file"] for d in map(json.loads, open(os.path.join(HERE, "labels.jsonl"))) if d["ann"]}
    out = {}
    for d in map(json.loads, open(os.path.join(HERE, "transcripts.jsonl"))):
        u = d["utts"]
        if masked and d["file"] in ann: out[d["file"]] = (u[1]["start"] if len(u) > 1 else None, (u[0]["start"], u[0]["end"]))
        elif not masked: out[d["file"]] = (u[0]["start"] if u else None, None)
    return out

def grow(fn):
    """Score audio [onset-0.25, onset+W] for each W; windows past the end of the file are clamped to the file."""
    def run(a, onset):
        steps, ms, s0 = [], [], max(0, int((onset - 0.25) * SR))
        for w in GROW:
            end = min(len(a), int((onset + w) * SR))
            t = time.perf_counter(); p = fn(a[s0:end]); ms.append((time.perf_counter() - t) * 1000)
            steps.append([round(onset + w, 2), round(float(p), 4)])
        return steps, ms
    return run

# ---------- models ----------
def aiamd():
    sys.path.insert(0, os.path.join(M, "aiamd", "v2.4"))
    import inference as inf
    det = inf.AmdDetector()
    def run(a, onset):
        t = time.perf_counter(); r = det.predict(a, SR); dt = (time.perf_counter() - t) * 1000
        if r["p_machine"] is None: return [], []
        n = len(r["p_machine_per_window"])
        # one call scores every window at once (causal GRU); per-window cost = total / windows
        return [[e, p] for e, p in zip(r["window_end_s"], r["p_machine_per_window"])], [dt / n] * n
    return run

def whisper_tel():
    import torch
    from transformers import AutoFeatureExtractor, WhisperForAudioClassification
    d = os.path.join(M, "whisper_telephony")
    fe, m = AutoFeatureExtractor.from_pretrained(d), WhisperForAudioClassification.from_pretrained(d).eval()
    torch.set_num_threads(4)
    def p(x):  # streaming_amd.py: last <=10 s, padded to 30 s; machine = 1 - p(human)
        with torch.no_grad():
            f = fe(x[-10 * SR:], sampling_rate=SR, return_tensors="pt")
            return 1 - float(torch.softmax(m(**f).logits, -1)[0, 0])
    def run(a, onset):  # its own cadence: first at 0.8 s, then every 0.5 s, from call start
        steps, ms = [], []
        for e in np.arange(0.8, min(len(a) / SR, 10) + 0.01, 0.5):
            t = time.perf_counter(); q = p(a[: int(e * SR)]); ms.append((time.perf_counter() - t) * 1000)
            steps.append([round(float(e), 2), round(q, 4)])
        return steps, ms
    return run

def wav2vec():
    import torch
    from transformers import AutoFeatureExtractor, Wav2Vec2ForSequenceClassification
    d = os.path.join(M, "wav2vec_vm")
    fe, m = AutoFeatureExtractor.from_pretrained(d), Wav2Vec2ForSequenceClassification.from_pretrained(d).eval()
    torch.set_num_threads(4)
    def p(x):
        with torch.no_grad():
            return float(torch.softmax(m(**fe(x, sampling_rate=SR, return_tensors="pt")).logits, -1)[0, 1])
    return grow(p)

def whisper_vm():
    import pickle
    from faster_whisper import WhisperModel
    from joblib import numpy_pickle
    from scipy import sparse
    import re
    def normalize_text(t):  # copied from the repo's scripts/utils.py (which imports pydub)
        t = re.sub(r"\b(hi|hello)\b", " ", (t or "").lower().strip())
        return re.sub(r"\s+", " ", t).strip()
    class Safe(numpy_pickle.NumpyUnpickler):  # the joblib is a pickle: allow only sklearn/numpy/scipy classes
        def find_class(self, mod, name):
            if mod.split(".")[0] in ("sklearn", "numpy", "scipy", "joblib") or (mod, name) in (("builtins", "slice"), ("copyreg", "_reconstructor"), ("builtins", "object")):
                return super().find_class(mod, name)
            raise pickle.UnpicklingError(f"blocked {mod}.{name}")
    numpy_pickle.NumpyUnpickler = Safe
    b = numpy_pickle.load(os.path.join(M, "whisper_vm", "text_cls.joblib"))
    w = WhisperModel(os.path.join(M, "whisper_vm", "ct2"), device="cpu", compute_type="int8", cpu_threads=4)
    def p(x):  # max_new_tokens: uncapped it loops "Bye. Bye..." for 40+ s/window. ws_server.py: language="en", beam 1, TF-IDF+LR on the normalized transcript
        text = normalize_text("".join(s.text for s in w.transcribe(x, language="en", beam_size=1, condition_on_previous_text=False, max_new_tokens=40, without_timestamps=True)[0]).strip())
        X = sparse.hstack([b["word_v"].transform([text]), b["char_v"].transform([text])])
        return 1 - b["clf"].predict_proba(X)[0, 1]
    return grow(p)

def _onnx(name, feats):
    import onnxruntime as ort
    s = ort.InferenceSession(os.path.join(M, "vicigeek", name)); i = s.get_inputs()[0].name
    def p(x):
        o = s.run(None, {i: feats(x)[None].astype(np.float32)})[0][0]
        e = np.exp(o - o.max()); return float(e[1] / e.sum())  # index 1 = voicemail (repo scripts)
    return grow(p)

def _mfcc(x, n=40):
    import librosa
    return librosa.feature.mfcc(y=x, sr=SR, n_mfcc=n)

def _fix(m, T):  # predict_wav_attn.py: first T frames, zero-pad
    return m[:, :T] if m.shape[1] >= T else np.pad(m, ((0, 0), (0, T - m.shape[1])))

def vg_mlp(): return _onnx("voicemail_model.onnx", lambda x: _mfcc(x).mean(1))
def vg_cnn(): return _onnx("voicemail_cnn_20250411_184659.onnx", lambda x: _fix(_mfcc(x), 100))
def vg_attn(): return _onnx("voicemail_cnn_attn_20250411_191701.onnx", lambda x: _fix(_mfcc(x), 100))

def vg_h5():
    # shortcut: no inference script ships for this file; input (39,150,1) guessed as 13 MFCC + delta + delta2, 150 frames
    import keras, librosa
    m = keras.models.load_model(os.path.join(M, "vicigeek", "cnn_voicemail_classifier.h5"), compile=False)
    def p(x):
        c = _mfcc(x, 13); f = _fix(np.vstack([c, librosa.feature.delta(c), librosa.feature.delta(c, order=2)]), 150)
        return float(m(f[None, :, :, None], training=False).numpy()[0, 1])
    return grow(p)

MODELS = dict(aiamd=aiamd, whisper_tel=whisper_tel, wav2vec=wav2vec, whisper_vm=whisper_vm,
              vg_mlp=vg_mlp, vg_cnn=vg_cnn, vg_attn=vg_attn, vg_h5=vg_h5)

if __name__ == "__main__":
    name, masked = sys.argv[1], "--masked" in sys.argv; run = MODELS[name]()
    os.makedirs(os.path.join(HERE, "scores"), exist_ok=True)
    on = onsets(masked)
    shard = next((a[8:] for a in sys.argv if a.startswith("--shard=")), "")  # "k/n": every n-th file, for slow models
    if shard:
        k, n = map(int, shard.split("/")); base = os.path.join(HERE, "scores", f"{name}{'.masked' if masked else ''}.jsonl")
        done = {json.loads(l)["file"] for l in open(base) if l.endswith("\n")} if os.path.exists(base) else set()
        on = {f: on[f] for f in sorted(set(on) - done)[k::n]}
    with open(os.path.join(HERE, "scores", f"{name}{'.masked' if masked else ''}{'.' + shard.replace('/', 'of') if shard else ''}.jsonl"), "w") as out:
        for f in sorted(on):
            a, sr = sf.read(os.path.join(HERE, "..", "..", "live_calls", f), dtype="float32"); assert sr == SR
            o, span = on[f]
            if span: a = a.copy(); a[max(0, int((span[0] - 0.05) * SR)): int((span[1] + 0.05) * SR)] = 0  # silence the announcement
            steps, ms = run(a, o) if o is not None else ([], [])
            out.write(json.dumps({"file": f, "steps": steps, "ms": [round(x, 1) for x in ms]}) + "\n")
    print(name, "done", len(on))
