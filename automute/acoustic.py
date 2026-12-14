"""Acoustic decider (user policy 2026-11-28, research/jev_no_asr/REPORT.md "AND combo + side-conversation"): no transcription.
Same interface as fast.Fast / live.Live (subclass of Fast: dom(), call split/rejoin handling, push(), save and inbound are Fast's).
- Unmute on timing: Silero VAD -> fast.FastUnmute (greeting + pause, or silent pickup, t <= 3 s).
- Every 0.5 s of audio while t <= 5 s: acoustic features (features.py) ->
    local rule: >= 1.5 s of speech with no 0.6 s pause yet, or a >= 500 Hz pure tone
    Jev feat_v2 (jev-1.14.0): P(vm + screener + menu) >= 0.5
  both machine -> hang up (re-mute first if unmuted). They disagree -> unmute:
    disagree="any" (user policy): either direction
    disagree="rule_only": only rule machine + Jev not; plus P(human) >= 0.9 unmute at t >= 3 s
  Jev down / error / slower than JEV_TIMEOUT -> the rule alone decides hang-ups (no disagreement unmute).
  disagree="jev" (user policy 2026-11-30, the default): the rule is shown but never acts; Jev machine -> hang up; P(human) >= 0.9 unmutes at t >= 2.5 s.
    Jev down -> no hang-up. Replay: machines heard 20/315 vs 82 for "any", 0/41 humans hung up (before the 2.5 s human unmute; with it: 23/315).
Checks run off the audio thread; each verdict is applied when it arrives (post -> worker queue -> result()).
Verdicts from an earlier call, or after a hang-up, are dropped.
Panel transcript (Transcript): Whisper large-v3 on each finished utterance (bridge.Segmenter end of speech), on its own
thread, shown as final tx lines. It never feeds a decision."""
import json, threading, time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutTimeout
from pathlib import Path
import numpy as np
from fast import Fast, FRAME, SR
from bridge import Segmenter, STT, clean
from features import call_frames, feats, state
HERE = Path(__file__).parent

H, L, UNTIL, STEP, U_HUMAN, U_AFTER, J_AFTER, JEV_TIMEOUT = 0.5, 1.5, 5.0, 0.5, 0.9, 3.0, 2.5, 1.5
PRE = 31  # pre-roll frames (fast.Fast deque maxlen); features treat buffer start as t = -1.0 s
pm = lambda p: p.get("voicemail", 0) + p.get("call_screener", 0) + p.get("phone_menu", 0)

def rule(d):  # same as research/jev_no_asr/combo.py rule (combo.py loads data files at import, so not imported)
    return (d["first_turn"] or 0) >= L and d["first_pause_ongoing"] or any(hz >= 500 for _, _, hz in d["tones"])

class Probs:  # replays the live VAD probabilities into features.call_frames (no second VAD pass)
    def __init__(self, p): self.p, self.i = p, 0
    def reset(self): self.i = 0
    def __call__(self, _): self.i += 1; return self.p[self.i - 1]

USAGE, USAGE_LOCK = HERE / "jev_usage.jsonl", threading.Lock()  # one line per Jev request (dashboard: tokens + cost)
PRICE = 0.042 / 1e6  # $ per Jev input token; output is free

class Jev:
    """jev(state) -> (probs|None, ms). Never raises. Key from .env (never printed)."""
    URL, MODEL = "https://api.typesafe.ai/v1/systemone", "jev-1.14.0"
    def __init__(self):
        import ssl, certifi
        self.key = next(l.split("=", 1)[1].strip() for l in open(HERE / ".env") if l.startswith("TYPESAFE_API_KEY="))
        self.ctx = ssl.create_default_context(cafile=certifi.where())
        self.q = json.load(open(HERE / "jev_prompt.json"))  # = research/jev_no_asr/prompts/feat_v2.json
    def jev(self, st):
        import urllib.request
        body = json.dumps({"model": self.MODEL, "state": st, "questions": self.q}).encode()
        req = urllib.request.Request(self.URL, body, {"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"})
        t = time.perf_counter(); probs = tok = None
        try:
            r = json.load(urllib.request.urlopen(req, timeout=5, context=self.ctx))
            probs, tok = r["answers"]["who_answered"].get("probabilities"), r.get("usage", {}).get("input_tokens")
        except Exception as e: print("jev failed:", type(e).__name__, str(e)[:120], flush=True)
        ms = round((time.perf_counter() - t) * 1000)
        try:  # cost log only: must never cost a verdict
            with USAGE_LOCK, open(USAGE, "a") as f: f.write(json.dumps({"ts": round(time.time(), 2), "tok": tok, "ms": ms, "ok": probs is not None}) + "\n")
        except Exception as e: print("jev usage log failed:", e, flush=True)
        return probs, ms

WHISPER, MAX_AGE = "mlx-community/whisper-large-v3-mlx", 10.0
# allowed languages per phone-country language (copied from research/asr_round2/clips.py CANDS)
CANDS = {"en": ["en", "fr"], "nl": ["nl", "en", "fr"], "de": ["de", "en", "fr"], "fr": ["fr", "en"], "sv": ["sv", "en"],
         "da": ["da", "en"], "no": ["no", "en"], "es": ["es", "en"], "it": ["it", "en"], "pt": ["pt", "en"], "pl": ["pl", "en"],
         "fi": ["fi", "sv", "en"], "is": ["is", "en"], "cs": ["cs", "en"], "ar": ["ar", "en"]}

class Transcript:
    """Panel-only transcript on one worker thread (MLX streams are per thread: load and run on the same one).
    Language: Whisper auto-detect; off the phone country's set (CANDS) -> re-run forced to the country language ("rhyb").
    Jobs older than MAX_AGE s when their turn comes are dropped. stt: bridge.STT-like, injectable for tests."""
    def __init__(self, stt=None, repo=WHISPER):
        self.ex, self.dropped = ThreadPoolExecutor(1), 0
        t = time.perf_counter(); self.stt = stt or self.ex.submit(STT, repo).result()  # STT() loads + warms up
        self.load_s = time.perf_counter() - t
    def add(self, audio, lang, keep, out):  # keep() -> still worth doing; out(text, lang) runs on the worker thread
        self.ex.submit(self._run, time.monotonic(), audio, lang, keep, out)
    def _run(self, t0, audio, lang, keep, out):
        if time.monotonic() - t0 > MAX_AGE or not keep(): self.dropped += 1; return
        try:
            t = time.perf_counter(); r = self.stt(audio); cands = CANDS.get(lang); auto = r["lang"]
            if cands and r["lang"] not in cands: r = self.stt(audio, language=cands[0])
            text = clean(r)
            print(f"  transcript {len(audio) / SR:.1f} s audio in {(time.perf_counter() - t) * 1000:.0f} ms, {auto}->{r['lang']}"
                  f"{'' if text else ' FILTERED'}: {r['text'][:80]!r}", flush=True)
            if text: out(text, r["lang"])
        except Exception as e: print("transcript failed:", e, flush=True)

class Acoustic(Fast):
    def __init__(self, jev, send, pause=lambda: None, save=lambda k, r, m=None: None, sim=False, disagree="any", transcript=None, resume=lambda: None):
        assert disagree in ("any", "rule_only", "jev")
        super().__init__(send, pause, save, sim, resume)
        self.jev, self.disagree, self.http, self.jev_ex = jev, disagree, ThreadPoolExecutor(8), ThreadPoolExecutor(8)
        self.tr, self.seg, self.seg_cid = transcript, Segmenter(), None
        feats(call_frames(np.zeros(SR, np.float32), Probs([0.0] * (SR // FRAME))), 1.0, [])  # librosa warm-up (~0.45 s first call)

    def _frame(self, frame):
        c = self.call; c["rec"].append(frame); c["audio"] = c.get("audio") or bool(frame.any())
        t = time.perf_counter(); p = self.vad(frame); self.vad_ms = (time.perf_counter() - t) * 1000
        if "p" not in c: c["p"], c["pad"] = [], max(0, PRE - round(c["rule"].t / -0.032))  # short pre-roll: pad to 1 s
        c["p"].append(p)
        if self.tr: self._utterances(c, frame, p)
        if c["rule"].feed(p) and c["state"] == "muted": self._timing(c, frame)
        while self.pending and self.pending[0][0] <= c["rule"].t: self.result(self.pending.pop(0)[1])
        k = int((c["pad"] + len(c["rec"])) * FRAME / SR / STEP)  # whole half-seconds of (padded) buffer audio
        if k > c["n"] and k * STEP - 1 <= UNTIL + 1e-9 and not c["inbound"] and c["state"] != "hangup":
            c["n"] = k; job = (c, k * STEP, np.concatenate([np.zeros(c["pad"] * FRAME, np.float32)] + c["rec"]), [0.0] * c["pad"] + c["p"])
            if self.sim:
                r = self._check(*job); self.pending.append((c["rule"].t + (r["feat_ms"] + r["jev_ms"]) / 1000, r))
                self.pending.sort(key=lambda x: x[0])
            else: self.jev_ex.submit(self._bg, *job)
        self.push()

    def _utterances(self, c, frame, p):  # finished utterance -> transcript queue (never waits)
        if self.seg_cid != c["cid"]: self.seg.reset(); self.seg_cid = c["cid"]
        for kind, _, buf in self.seg.feed(frame, c["rule"].t, p):
            if kind != "final": continue
            c["k"] = k = c.get("k", 0) + 1
            self.tr.add(buf, c["lang"], lambda: self.call is c, lambda text, lang, k=k:
                        self.send({"type": "tx", "cid": c["cid"], "id": c["cid"] * 1000 + k, "text": text, "final": True, "lang": lang}))

    def _check(self, c, n, audio, p):
        """features + rule + Jev for buffer second n (t = n - 1). Jev slower than JEV_TIMEOUT counts as down."""
        t0 = time.perf_counter()
        d = feats(call_frames(audio, Probs(p)), n, []); rm = bool(rule(d)); st = state(d)
        fms = (time.perf_counter() - t0) * 1000
        if self.sim: probs, jms = self.jev.jev(st)
        else:
            f = self.http.submit(self.jev.jev, st)
            try: probs, jms = f.result(timeout=JEV_TIMEOUT)
            except FutTimeout: probs, jms = None, JEV_TIMEOUT * 1000
        if jms > JEV_TIMEOUT * 1000: probs, jms = None, JEV_TIMEOUT * 1000  # too slow: use the rule alone, now
        return {"cid": c["cid"], "n": n, "t": round(n - 1, 2), "rule": rm, "first_turn": d["first_turn"], "probs": probs,
                "feat_ms": round(fms, 1), "jev_ms": jms}

    def _bg(self, c, n, audio, p):  # worker thread
        if self.call is not c: return  # call already over: skip stale work
        try: r = self._check(c, n, audio, p)
        except Exception as e: print("check failed:", e, flush=True); return
        self.post(r)

    def result(self, r):
        c = self.call
        if not c or not self.connected or r["cid"] != c["cid"] or c["inbound"] or c["state"] == "hangup": return
        p, rm = r["probs"], r["rule"]; jm = None if p is None else pm(p) >= H
        act = ("hangup" if jm else "unmute" if r["t"] >= J_AFTER and c.get("audio") and (p or {}).get("human", 0) >= U_HUMAN else None) if self.disagree == "jev" else \
              ("hangup" if rm else None) if jm is None else "hangup" if rm and jm else \
              "unmute" if rm != jm and (self.disagree == "any" or rm) else \
              "unmute" if self.disagree == "rule_only" and r["t"] >= U_AFTER and p.get("human", 0) >= U_HUMAN else None
        jtxt = "Jev down" if p is None else f"Jev P(m) {pm(p):.2f} P(h) {p.get('human', 0):.2f}"
        rtxt = f"rule {'MACHINE' if rm else 'not machine'} ({r['first_turn'] or 0:.1f} s speech)"
        print(f"  call {c['cid']} t={r['t']:+.1f} at {c['rule'].t:+.2f} feat {r['feat_ms']:.0f} ms jev {r['jev_ms']} ms {rtxt} {jtxt} -> {act or '-'}", flush=True)
        c["checks"].append({"t": round(c["rule"].t, 2), "at": round(r["t"], 1), "rule": bool(rm), "pm": round(pm(p), 2) if p else None,
                            "ph": round(p.get("human", 0), 2) if p else None, "act": act})
        if r["n"] >= c["shown"]:  # verdicts can arrive out of order; the panel keeps the newest
            c["shown"] = r["n"]
            self.send({"type": "tx", "cid": c["cid"], "id": c["cid"] * 1000, "final": False, "lang": None,
                       "text": f"t {r['t']:+.1f} s: {rtxt} · {jtxt}" + (f" → {act}" if act else ""),
                       "label": ("machine" if jm else "human" if jm is False else "?") if self.disagree == "jev" else
                                "machine" if rm and jm is not False else "human" if jm is False and not rm else "?",
                       "conf": round(pm(p), 2) if p else 0})
        if act == "hangup": self._set("hangup", f"{'re-mute + ' if c['state'] == 'unmuted' else ''}" + (f"Jev P(m) {pm(p):.2f}" if self.disagree == "jev" else
                                      "rule" + (f" + Jev P(m) {pm(p):.2f}" if p else " (Jev down)")))
        elif act == "unmute" and c["state"] == "muted":
            self._set("unmuted", f"P(human) {p.get('human', 0):.2f}" if self.disagree == "jev" or rm == jm else f"disagree: rule {'machine' if rm else 'not'}, Jev P(m) {pm(p):.2f}")
        self.push()
