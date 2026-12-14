"""Shared pieces: Silero VAD, utterance Segmenter, Whisper STT, hallucination filter, call-split rule (same_call).
The --old decider also uses the text rules, the Haiku pool and Call. Never touches the mic or any output device."""
import difflib, json, re, shutil, subprocess, threading
from pathlib import Path
import numpy as np, onnxruntime as ort

HERE = Path(__file__).parent
SR, FRAME = 16000, 512
CLAUDE = shutil.which("claude") or "claude"  # --old only
VM = {"voicemail", "screener", "ivr"}

# ---------- VAD (Silero v6, faster-whisper's 64-sample-context export) ----------
class VAD:
    def __init__(self):
        self.s = ort.InferenceSession(str(HERE / "silero_vad_v6.onnx"))
        self.reset()
    def reset(self):
        self.h = np.zeros((1, 1, 128), np.float32); self.c = self.h.copy(); self.ctx = np.zeros(64, np.float32)
    def __call__(self, frame):
        x = np.concatenate([self.ctx, frame])[None].astype(np.float32); self.ctx = frame[-64:]
        p, self.h, self.c = self.s.run(None, {"input": x, "h": self.h, "c": self.c})
        return float(p.ravel()[0])

class Segmenter:
    """Feed 512-sample frames; yields ('sound'|'partial'|'final', audio_t, buf). End of speech after `tail` s."""
    def __init__(self, tail=0.6, partial_every=0.5, max_len=15.0, thr=0.5):
        self.vad, self.tail, self.every, self.max, self.thr = VAD(), tail, partial_every, max_len, thr
        self.reset()
    def reset(self):
        self.vad.reset(); self.buf, self.silent, self.next_partial = [], 0, None
    def feed(self, frame, t, p=None):  # p: a speech probability already computed for this frame (skips our own VAD)
        p = self.p = self.vad(frame) if p is None else p; ev = []
        rms = float(np.sqrt(np.mean(frame ** 2)))
        if p > self.thr or rms > 0.01: ev.append(("sound", t, None))  # any sound restarts the grace timer
        if p > self.thr:
            if not self.buf: self.next_partial = t + self.every
            self.buf.append(frame); self.silent = 0
        elif self.buf:
            self.buf.append(frame); self.silent += 1
        if not self.buf: return ev
        dur = len(self.buf) * FRAME / SR
        if self.silent * FRAME / SR >= self.tail or dur >= self.max:
            audio = np.concatenate(self.buf[: len(self.buf) - self.silent] or self.buf)
            self.buf, self.silent = [], 0
            if len(audio) / SR >= 0.25: ev.append(("final", t, audio))
        elif t >= self.next_partial and self.silent == 0:
            self.next_partial = t + self.every
            ev.append(("partial", t, np.concatenate(self.buf)))
        return ev

# ---------- STT ----------
class STT:
    def __init__(self, model="mlx-community/whisper-large-v3-turbo"):
        import mlx_whisper; self.m, self.model = mlx_whisper, model
        self(np.zeros(SR, np.float32))  # load + warm
    def __call__(self, audio, task="transcribe", language=None):
        r = self.m.transcribe(audio, path_or_hf_repo=self.model, condition_on_previous_text=False, task=task, language=language,
                              temperature=0.0, verbose=None)
        seg = r.get("segments") or [{}]
        return {"text": r["text"].strip(), "lang": r.get("language"),
                "no_speech": max(s.get("no_speech_prob", 0) for s in seg),
                "logprob": min(s.get("avg_logprob", 0) for s in seg),
                "cr": max(s.get("compression_ratio", 0) for s in seg)}

# ---------- hallucination filter + dialer announcements ----------
HALLU = {"thank you", "thank you very much", "thanks for watching", "you", "bye", "시청해주셔서 감사합니다",
         "おやすみなさい", "ご視聴ありがとうございました", "продолжение следует", "субтитры сделал dimatorzok",
         "sous-titrage st' 501", "untertitel im auftrag des zdf", "amara.org"}
DIALER = re.compile(r"\b\w*\s?pool call for\b.*", re.I)  # Maestro's own "Cross pool call for X" announcement
norm = lambda s: re.sub(r"[^\w\s']", "", s.lower()).strip()

FILLER = {"oh", "well", "mm", "mhm", "hmm", "uh", "um", "ah", "eh", "so"}

def clean(r):
    """Returns usable text or '' (filtered: never unmutes, never classified)."""
    text = DIALER.sub("", r["text"]).strip()
    if not norm(text) or norm(text) in HALLU or any(norm(text) == h for h in HALLU): return ""
    if set(norm(text).split()) <= FILLER: return ""  # ASR turns noise into "Oh"/"Well" (Joseph, Ahmed 2026-11-27)
    if r["cr"] > 2.4 or (r["no_speech"] > 0.6 and r["logprob"] < -1.0): return ""
    return text

# ---------- rules (high precision; only ever keep the call muted) ----------
RULES = [(c, re.compile(p, re.I)) for c, p in [
    ("voicemail", r"leave (me )?(a |your )?(brief )?message|after the (tone|beep)|forwarded to (voice|an automated)|"
                  r"not available|trying to reach|not in service|can't (come to|take|get to) (the phone|your call)|voice ?mail|"
                  r"messaging service|does not want to be disturbed|nicht erreichbar|nach dem (signal)?ton|mobilbox|"
                  r"nicht gestört werden|n'est pas disponible|laisse[rz]? (un|votre) message|après le bip|messagerie|"
                  r"répondeur|ne souhaite pas être dérangé|no está disponible|deje su mensaje|buzón de voz|"
                  r"não está disponível|deixe (a )?sua mensagem|caixa postal|voicemail van|spreek een bericht|"
                  r"telefonsvarer|non è raggiungibile|segreteria|non vuole essere disturbato|röstbrevlåda|kan inte nås|"
                  r"بعد سماع الصفارة|غير متاح"),
    ("screener", r"record your name and reason|reason for calling|i'm gemini|call assist|recorded line|"
                 r"i'm an ai assistant|registri il tuo nome"),
    ("ivr", r"press (one|two|1|2)|please hold|choose from the following|tapez|drücken sie|"
            r"\bfor calling\b(?! me)|menu options|listen carefully")]]  # company menus ("Thanks for calling Severn Trent"), live 2026-11-27

GREET = re.compile(r"((hello|hallo|hullo|allo|allô|alo|aló|hola|olá|ola|hi|hey|yes|yeah|yep|ja|jo|oui|sì|si|sí|pronto|"
                   r"speaking|bonjour|guten tag|buenos días|bom dia|goedendag|hej|ciao|who is (this|it)|who's (this|calling)|"
                   r"wer ist da|qui est-ce|c'est qui|quién es|ja bitte|am apparat|al habla|parlez)\W*){1,4}", re.I)

def greeting(text):
    """A bare greeting/'who is this' = human per spec; unmute without waiting for the LLM."""
    return bool(GREET.fullmatch(text.strip())) and not rule(text)

def name_only(text, name):
    """Lead's own name and nothing else (no hello/speaking): typical voicemail name recording, e.g.
    "Jane Doe … is busy at the moment". Hold instead of unmuting; grace still unmutes a silent human."""
    words = re.findall(r"[^\W\d_]+", text.lower())
    if not words or len(words) > 4 or GREET.search(text): return False
    names = [n for n in re.findall(r"[^\W\d_]+", name.lower()) if len(n) >= 3]
    return any(difflib.SequenceMatcher(None, w, n).ratio() >= 0.75 for w in words for n in names)

REJOIN = 1.5  # s: "Call connected" that drops and comes back this fast is the same call; a real redial rings longer

def same_call(prev_name, name, was_connected, gap):
    """Whether a "connected" DOM update continues the current call (prev_name None = no call). Only a name change or a
    real reconnect starts a new call. The phone is never compared: it vanished from the DOM mid-call and split
    a live call (2026-11-27). A status flicker split another (same key, 0 s gap)."""
    return prev_name is not None and name == prev_name and (was_connected or gap <= REJOIN)

def rule(text):
    return next((c for c, p in RULES if p.search(text)), None)

# ---------- Haiku pool (warm stream-json sessions, recycled every 100 checks) ----------
LABEL = re.compile(r'"label"\s*:\s*"(\w+)".*?"confidence"\s*:\s*([0-9.]+)\s*[,}]', re.S)

class Session:
    def __init__(self, prompt):
        self.p = subprocess.Popen([CLAUDE, "-p", "--model", "haiku", "--tools", "", "--system-prompt", prompt,
                                   "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
                                   "--include-partial-messages"],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  text=True, bufsize=1)
        self.n, self.pending = 0, False
    def ask(self, content):
        """Returns as soon as the streamed text holds a complete label+confidence (no waiting for the rest)."""
        if self.pending: self._drain()
        self.p.stdin.write(json.dumps({"type": "user", "message": {"role": "user", "content": content}}) + "\n")
        self.p.stdin.flush(); self.n += 1; self.pending, text = True, ""
        for line in self.p.stdout:
            if line.startswith('{"type":"result"'):
                self.pending = False; return json.loads(line).get("result") or text
            if '"text_delta"' in line:
                text += json.loads(line).get("event", {}).get("delta", {}).get("text", "")
                if LABEL.search(text): return text
        raise RuntimeError("claude session died")
    def _drain(self):
        for line in self.p.stdout:
            if line.startswith('{"type":"result"'): self.pending = False; return
        raise RuntimeError("claude session died")
    def close(self):
        try: self.p.stdin.close(); self.p.wait(5)
        except Exception: self.p.kill()

class Pool:
    def __init__(self, recycle=30, prompt="haiku_prompt.txt"):
        self.prompt, self.recycle = (HERE / prompt).read_text(), recycle
        self.active = self._warm(); self.spare = None; self._spawn_spare()
    def _warm(self):
        s = Session(self.prompt); s.ask("[0.0s since pickup] (nothing heard yet)"); return s
    def _spawn_spare(self):
        def go(): self.spare = self._warm()
        self.t = threading.Thread(target=go, daemon=True); self.t.start()
    def classify(self, snapshot):
        if self.active.n >= self.recycle and self.spare:
            old, self.active, self.spare = self.active, self.spare, None
            threading.Thread(target=old.close, daemon=True).start(); self._spawn_spare()
        try: out = self.active.ask(snapshot)
        except Exception:  # dead session: fall back to spare, answer unsure (fail safe = unmute)
            self.t.join(); self.active, self.spare = self.spare, None; self._spawn_spare()
            return "unsure", 0.0, ""
        m = LABEL.search(out)
        return (m.group(1), float(m.group(2)), out) if m else ("unsure", 0.0, out)

# ---------- per-call state (the lock lives here, not in the model) ----------
class Call:
    GRACE = 3.0
    # LiveKit AMD: an unsure line never decides, the next one does; after UNSURE_CAP unsure lines, unmute.
    # Silence after an unsure line waits GRACE_UNSURE instead of GRACE (machines pause too: Joseph, Harrison).
    UNSURE_CAP, GRACE_UNSURE = 1, 3.0  # = old behavior; replay-tested candidate 2, 6.0 awaits user OK
    def __init__(self, connect_t, inbound=False, cid=0):
        self.cid, self.asked = cid, False
        self.connect, self.state, self.why = connect_t, "muted", ""
        self.utts, self.last_sound, self.events, self.vm_seen = [], connect_t, [], False
        self.unsure = 0
        if inbound: self._set("unmuted", connect_t, "inbound")
    def _set(self, state, t, why):
        self.state, self.why = state, why; self.events.append((t, state, why))
    @property
    def locked(self): return self.state in ("unmuted", "hangup")
    def sound(self, t):
        self.last_sound = t
    def tick(self, t):
        # pauses inside a machine's message aren't a silent human (Raffi IVR 2026-11-27)
        if not self.locked and not self.vm_seen and t - self.last_sound >= (self.GRACE_UNSURE if self.unsure else self.GRACE): self._set("unmuted", t, "grace")
    def snapshot(self, partial_text, t, last_word_t):
        text = " ".join(self.utts + ([partial_text] if partial_text else [])) or "(nothing heard yet)"
        tag = f"CALL {self.cid} ({'same call, updated transcript' if self.asked else 'NEW CALL: forget every earlier call'})"
        self.asked = True
        return f"{tag} [{t - self.connect:.1f}s since pickup, last word {max(0, t - last_word_t):.1f}s ago] {text}"
    def decide(self, text, label, conf, final, t):
        """Apply one classifier verdict. Returns the action taken or None."""
        if self.locked: return None
        hit = rule(text)  # rules see only the current utterance, so bleed from an earlier line can't stick
        if label in VM and (conf >= 0.95 or (hit == label and conf >= 0.9)):
            self._set("hangup", t, f"{label} {conf:.2f}{' +rule' if hit else ''}"); return "hangup"
        if hit or (label in VM and conf >= 0.9):
            self.vm_seen = self.vm_seen or bool(hit) or label in VM; return "muted"
        if final and label not in VM:  # a VM-ish final never unmutes; grace still covers a misjudged human (Samir 2026-11-27)
            if label != "human":
                self.unsure += 1
                if self.unsure < self.UNSURE_CAP: return "muted"
            self._set("unmuted", t, f"{label} {conf:.2f}"); return "unmute"
        return None

if __name__ == "__main__":  # self-check of the state machine (no models needed)
    c = Call(0.0); assert c.decide("Hi, this is Mark", "human", .9, False, 1) is None and c.state == "muted"
    assert c.decide("please leave a message", "human", .9, True, 2) == "muted"
    assert c.decide("Hello? Who is this?", "human", .95, True, 3) == "unmute" and c.locked
    assert c.decide("leave a message", "voicemail", .99, True, 4) is None and c.state == "unmuted"
    c = Call(0.0); assert c.decide("If you record your name and reason for calling", "screener", .92, True, 1) == "hangup"
    c = Call(0.0); assert c.decide("he is not available", "voicemail", .92, True, 1) == "hangup"
    c = Call(0.0); assert c.decide("Bonjour", "voicemail", .92, True, 1) == "muted"
    c = Call(0.0); c.tick(2.9); assert c.state == "muted"; c.sound(2.5); c.tick(5.4); assert c.state == "muted"
    c.tick(5.6); assert c.state == "unmuted" and c.why == "grace"
    assert Call(0, inbound=True).state == "unmuted"
    Call.UNSURE_CAP, Call.GRACE_UNSURE = 2, 6.0
    c = Call(0.0); c.sound(1); assert c.decide("calls of battle", "unsure", .6, True, 1) == "muted"; c.tick(6.9); assert c.state == "muted"
    assert c.decide("Hm?", "unsure", .5, True, 8) == "unmute"
    c = Call(0.0); c.sound(1); c.decide("garbled", "unsure", .6, True, 1); c.tick(7.1); assert c.state == "unmuted" and c.why == "grace"
    c = Call(0.0); assert c.decide("You have free.", "voicemail", .85, True, 1) is None and c.state == "muted"
    assert clean({"text": "Oh", "cr": 0, "no_speech": 0, "logprob": 0}) == "" and clean({"text": "No", "cr": 0, "no_speech": 0, "logprob": 0})
    c = Call(0.0); c.decide("Thank you for calling Humber.", "ivr", .8, True, 1); c.tick(9); assert c.state == "muted"
    assert c.decide("Please listen carefully as our menu options have changed.", "ivr", .93, True, 10) == "hangup"
    c = Call(0.0); c.decide("x", "voicemail", .92, False, 1); assert c.decide("y", "voicemail", .8, True, 2) is None
    assert c.decide("Hello? Who is this?", "human", .9, True, 3) == "unmute"
    assert greeting("Hello?") and greeting("Ja, hallo?") and greeting("Allô, oui ?") and not greeting("Hello, you've reached John")
    assert clean({"text": "Thank you.", "cr": 1, "no_speech": 0, "logprob": 0}) == ""
    assert clean({"text": "Cross pool call for flow state.", "cr": 1, "no_speech": 0, "logprob": 0}) == ""
    assert rule("...بعد سماع الصفارة") == "voicemail" and rule("...is not available, please leave") == "voicemail"
    assert rule("Hello? Who is this?") is None and rule("Безмениший Voice Mail.") == "voicemail"
    assert name_only("their Doe.", "Jane Doe") and not name_only("Jane Doe speaking", "Jane Doe")
    assert not name_only("Hello?", "Jane Doe") and not name_only("Hi, this is Mark", "Jane Doe")
    assert rule("Thanks for calling 7 Trent.") == "ivr" and rule("Hi, thanks for calling me back") is None
    print("ok")
