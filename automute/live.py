"""Live bridge (default: acoustic.py policy + Whisper large-v3 panel transcript; --old: Whisper-small + Haiku): WebSocket on 127.0.0.1:8765 for the Automute extension.
In: binary float32 16 kHz mono frames (512 samples) of the dialer tab; JSON {"type":"dom"|"cfg", ...}.
Out: {"type":"state"|"tx"|"tr", ...}. Any worker crash exits the process so the socket closes and the
extension fails safe (gain 1). Reads your mic for the recording only (never mutes or changes a device); only pauses other media."""
import asyncio, bisect, collections, json, os, queue, shutil, subprocess, sys, threading, time, traceback, wave, weakref
import numpy as np
from aiohttp import web
from bridge import Segmenter, STT, Pool, Call, clean, greeting, name_only, norm, same_call, HALLU, SR, FRAME

CALLS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "live_calls")  # per-call audio for replay

MIC_DEV = None  # live Mic, set in main
MIC = {}  # id(tab frame) -> your mic's 512 samples taken when that frame arrived; dropped when the frame is freed

def save(key, frames, meta=None):
    """Stereo 16 kHz int16 WAV: left = the call (tab), right = your mic. Read back with load()."""
    if not frames: return
    os.makedirs(CALLS, exist_ok=True)
    name = f"{time.strftime('%Y%m%d-%H%M%S')}-{key.replace('|', '_').replace('/', '-').replace(' ', '-')}.wav"
    tab = np.concatenate(frames)
    mic = np.concatenate([MIC.get(id(f), np.zeros(FRAME, np.float32)) for f in frames])
    with wave.open(os.path.join(CALLS, name), "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((np.clip(np.stack([tab, mic], 1), -1, 1) * 32767).astype(np.int16).tobytes())
    if meta: json.dump({**meta, "saved": time.time()}, open(os.path.join(CALLS, name[:-4] + ".json"), "w"))
    print("  saved", name, flush=True)
    prune()
    if MIC_DEV: threading.Thread(target=MIC_DEV.reopen, daemon=True).start()  # between calls: follow a default-mic switch

def load(path):
    """(call, mic) float32 arrays from a live_calls WAV; mic is None for the older mono files."""
    with wave.open(str(path)) as w:
        a = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32).reshape(-1, w.getnchannels()) / 32768
    return a[:, 0].copy(), (a[:, 1].copy() if a.shape[1] > 1 else None)

def prune(cap=3 << 30):
    """Keep live_calls under `cap` bytes (3 GB ~ 25k min of stereo), deleting the oldest recordings first."""
    fs = sorted(f for f in os.listdir(CALLS) if f[:8].isdigit() and f.endswith(".wav"))
    size = {f: os.path.getsize(os.path.join(CALLS, f)) for f in fs}; total = sum(size.values())
    for f in fs:
        if total <= cap: break
        os.remove(os.path.join(CALLS, f)); total -= size[f]
        if os.path.exists(side := os.path.join(CALLS, f[:-4] + ".json")): os.remove(side)

class Mic:
    """The current default input (headset or desk mic) at 16 kHz, read only (never changes or mutes a device): the
    recording's right channel. Re-picks the default after every call, so switching mics takes effect from the next call."""
    def __init__(self):
        self.buf, self.lock, self.s, self.busy = np.zeros(0, np.float32), threading.Lock(), None, threading.Lock()
        self.reopen()
    def reopen(self):  # one at a time: back-to-back calls ran several at once -> PortAudio segfault (2026-11-30)
        if not self.busy.acquire(blocking=False): return
        try: self._reopen()
        finally: self.busy.release()
    def _reopen(self):
        import sounddevice as sd
        try:  # PortAudio hiccup between calls (2026-11-30 crashed the bridge): no mic this call, retry after it
            if self.s: self.s.close(); self.s = None
            sd._terminate(); sd._initialize()  # PortAudio caches devices; re-init to see the new default input
            name = sd.query_devices(kind="input")["name"]  # before start: a raise after it would orphan a running stream
            self.s = sd.InputStream(samplerate=SR, channels=1, dtype="float32", blocksize=FRAME, callback=self._cb); self.s.start()
        except Exception as e:
            print(f"mic reopen failed, recording silence until next call: {e}", flush=True); return
        if name != getattr(self, "name", None): print(f"recording your mic: {name}", flush=True)
        self.name = name
    def _cb(self, x, *_):
        with self.lock: self.buf = np.concatenate([self.buf, x[:, 0]])[-int(0.3 * SR):]  # keep <= 0.3 s: bounds call/mic skew
    def take(self):
        with self.lock: out, self.buf = self.buf[:FRAME], self.buf[FRAME:]
        return np.pad(out, (0, FRAME - len(out)))

class Resampler:
    """Native-rate chunks in, 16 kHz 512-sample frames out. Streaming soxr keeps filter state across chunks (no edge clicks)."""
    def __init__(self, rate):
        import soxr
        self.rs = soxr.ResampleStream(rate, SR, 1, dtype="float32") if rate != SR else None
        self.buf = np.zeros(0, np.float32)
    def __call__(self, x):
        y = self.rs.resample_chunk(x) if self.rs else x
        self.buf = np.concatenate([self.buf, y]); n = len(self.buf) // FRAME * FRAME
        out, self.buf = self.buf[:n].reshape(-1, FRAME), self.buf[n:]
        return list(out)

HERE = os.path.dirname(os.path.abspath(__file__))
SIM = os.path.join(HERE, "research", "jev_no_asr", "policy_user.jsonl")  # replayed current policy for calls saved before meta files
PRICE = 0.042 / 1e6  # $ per Jev input token (same as acoustic.PRICE; kept here so --old needs no acoustic import)

def research_tokens(cache={}):
    """(Jev requests, input tokens) logged by research runs; scanned once per process."""
    if not cache:
        import glob; n = tok = 0
        for f in glob.glob(os.path.join(HERE, "research", "**", "*.jsonl"), recursive=True):
            for l in open(f):
                try: t = json.loads(l).get("tok")
                except Exception: continue
                if isinstance(t, int): n += 1; tok += t
        cache.update(checks=n, tok=tok, usd=tok * PRICE)
    return cache

def jsonl(path):
    """Rows of a JSONL file; missing file or bad lines are skipped (the dashboard must keep working)."""
    if not os.path.exists(path): return []
    out = []
    for l in open(path):
        try: out.append(json.loads(l))
        except ValueError: pass
    return out

_ci, _ci_lock = {"t": 0.0, "v": None}, threading.Lock()
def calls_info():
    """Dashboard data, at most one build per 2 s: polls every 3 s while a build took 3+ s piled up and starved the bridge (2026-12-01)."""
    with _ci_lock:
        if time.time() - _ci["t"] > 2: _ci.update(v=_calls_info(), t=time.time())
        return _ci["v"]

def _calls_info():
    """Every recording (newest first) with its markers, plus Jev usage totals and per-call cost."""
    sim = {r["file"]: r for r in jsonl(SIM)}; use = sorted(jsonl(os.path.join(HERE, "jev_usage.jsonl")), key=lambda u: u["ts"]); out = []
    uts = [u["ts"] for u in use]
    for f in sorted((f for f in (os.listdir(CALLS) if os.path.isdir(CALLS) else []) if f[:8].isdigit() and f.endswith(".wav")), reverse=True):
        p = os.path.join(CALLS, f)
        try:
            with wave.open(p) as w: dur, ch = w.getnframes() / w.getframerate(), w.getnchannels()
        except Exception: continue
        try: meta = json.load(open(p[:-4] + ".json"))
        except Exception: meta = None  # none yet (older call) or unreadable
        end = time.mktime(time.strptime(f[:15], "%Y%m%d-%H%M%S")); tok = [u["tok"] or 0 for u in use[bisect.bisect_left(uts, end - dur):bisect.bisect_right(uts, end + 1)]]
        name, _, phone = f[16:-4].rpartition("_")
        r = {"file": f, "name": name.replace("-", " "), "phone": phone, "end": end, "dur": round(dur, 2), "stereo": ch == 2,
             "jev_checks": len(tok), "jev_tok": sum(tok), "jev_usd": sum(tok) * PRICE}
        if meta: r.update(src="live", connect_s=meta.get("connect_s"), log=meta.get("log", []), checks=meta.get("checks", []), inbound=meta.get("inbound"))
        elif f in sim:
            s = sim[f]; r.update(src="sim", connect_s=1.0, checks=[], inbound=False,
                                 log=[[s[k], st, "replayed policy"] for k, st in (("unmute_t", "unmuted"), ("hangup_t", "hangup")) if s.get(k) is not None])
        out.append(r)
    day = time.strftime("%Y%m%d"); t0 = time.mktime(time.strptime(day, "%Y%m%d"))
    tot = lambda us: {"checks": len(us), "tok": sum(u["tok"] or 0 for u in us), "usd": sum(u["tok"] or 0 for u in us) * PRICE,
                      "failed": sum(not u["ok"] for u in us), "ms_p50": sorted(u["ms"] for u in us)[len(us) // 2] if us else None}
    ui = os.path.join(HERE, "dashboard.html")
    return {"ui": os.path.getmtime(ui) if os.path.exists(ui) else 0, "calls": out, "jev": {"all": tot(use), "today": tot([u for u in use if u["ts"] >= t0])}, "price_per_mtok": PRICE * 1e6, "research": research_tokens(),
            "calls_today": sum(c["file"].startswith(day) for c in out)}

MEDIA = shutil.which("media-control") or "/opt/homebrew/bin/media-control"

def pause_media():
    """Human on the line: pause other media only if something is playing (explicit pause, never a toggle). Returns True when it
    paused, so resume_media plays only what it paused."""
    try:
        r = subprocess.run([MEDIA, "get"], capture_output=True, text=True, timeout=2)
        if (json.loads(r.stdout or "null") or {}).get("playing"):
            subprocess.run([MEDIA, "pause"], timeout=2); return True
    except Exception as e: print("media pause skipped:", e, flush=True)
    return False

def resume_media():
    """Call muted again, hung up or over, after pause_media paused something: play."""
    try: subprocess.run([MEDIA, "play"], timeout=2)
    except Exception as e: print("media resume skipped:", e, flush=True)

class Live:
    """All call logic; stt/pool/send injected so it can be tested without models or a socket."""
    def __init__(self, stt, pool, send, pause=pause_media):
        self.stt, self.pool, self.send, self.pause = stt, pool, send, pause
        self.seg, self.call, self.key, self.connected, self.cid = Segmenter(), None, None, False, 0
        self.t, self.enabled, self.sent, self.uid, self.todo = 0.0, True, None, 0, []
        self.burst = None  # (start, last) of the current sound burst; bursts < 0.4 s (beeps) don't reset grace
        self.rec = []  # current call's audio, saved when the call ends
        # "Call connected" shows up after the person starts talking; keep the last 1 s so the first word isn't lost
        self.pre = collections.deque(maxlen=int(1.0 * SR / FRAME))
        self.lvl = [0.0, 0.0, 0]  # per-second max rms, max vad, sound events (debug log while undecided)

    def dom(self, d):
        key = f"{d.get('name', '')}|{d.get('phone', '')}"
        cont = d["connected"] and same_call(self.key.split("|")[0] if self.call else None, d.get("name", ""), self.connected, 1e9)
        if cont: self.key = key  # phone appeared/vanished mid-call: same call; End call checks the key on screen
        if self.call and not cont: save(self.key, self.rec); self.rec = []
        if d["connected"] and not cont:  # new call: name change or reconnect
            self.cid += 1; self.key, self.todo = key, []
            self.call = Call(self.t, d.get("inbound", False), self.cid); self.seg.reset(); self.burst = None
            pre, n = list(self.pre), len(self.pre); self.pre.clear()
            for i, f in enumerate(pre): self._frame(f, self.t - (n - 1 - i) * FRAME / SR, 0)
        elif not d["connected"]: self.call = None
        elif d.get("inbound") and self.call and not self.call.locked: self.call._set("unmuted", self.t, "inbound")
        self.connected = d["connected"]; self.push()

    def push(self):
        st = self.call.state if self.call else "muted"
        why = self.call.why if self.call else "no call"
        if (st, self.cid) == self.sent: return
        self.sent = (st, self.cid)
        self.send({"type": "state", "state": st, "why": why, "key": self.key, "cid": self.cid})
        if st == "unmuted" and self.enabled: threading.Thread(target=self.pause, daemon=True).start()

    def audio(self, frame, backlog=0):
        self.t += FRAME / SR
        if not self.call: self.pre.append(frame); return
        self._frame(frame, self.t, backlog)

    def _frame(self, frame, t, backlog):
        """One frame of the current call at audio time t (t < connect for pre-roll frames)."""
        c = self.call
        self.rec.append(frame)
        evs = self.seg.feed(frame, t)
        L = self.lvl; L[0] = max(L[0], float(np.sqrt(np.mean(frame ** 2)))); L[1] = max(L[1], self.seg.p)
        L[2] += any(k == "sound" for k, *_ in evs)
        if int(t) != int(t - FRAME / SR):
            if not c.locked: print(f"  lvl call {c.cid} +{t - c.connect:4.1f}s rms {L[0]:.4f} vad {L[1]:.2f} sound {L[2]}/31", flush=True)
            self.lvl = [0.0, 0.0, 0]
        if any(k == "sound" for k, *_ in evs):
            b0 = self.burst[0] if self.burst else t
            self.burst = (b0, t)
            if t - b0 >= 0.4: c.sound(max(t, c.connect))  # pre-roll sound counts from connect
        elif self.burst and t - self.burst[1] > 0.3: self.burst = None
        for kind, et, buf in evs:
            if kind == "sound": continue
            final = kind == "final"
            if not final and backlog > 4: continue  # stale partial: we're catching up
            r = self.stt(buf); text = clean(r)
            if not text:
                if final: print(f"  filtered: {r['text']!r}", flush=True)
                # Whisper turns short real greetings into "Thank you." (two calls, 2026-11-27): an unclear reply
                if final and not c.locked and not c.utts and norm(r["text"]) in HALLU and c.decide(r["text"], "unsure", 0.0, True, t):
                    self.send({"type": "tx", "cid": c.cid, "id": self.uid, "text": "(unclear)", "final": True, "lang": r["lang"]})
                    self.uid += 1
                continue
            msg = {"type": "tx", "cid": c.cid, "id": self.uid, "text": text, "final": final, "lang": r["lang"]}
            if not c.locked:
                if final and greeting(text): label, conf = "human", 1.0
                else: label, conf, _ = self.pool.classify(c.snapshot(text, t, et))
                hold = final and name_only(text, (self.key or "").split("|")[0])
                c.decide(text, label, conf, final and not hold, t); msg.update(label=label, conf=conf)
                if final and not c.locked: c.utts.append(text)
            self.send(msg)
            if final:
                if r["lang"] != "en": self.todo.append((c.cid, self.uid, buf))
                self.uid += 1
        if not self.burst: c.tick(t)  # a burst in progress holds grace until we know its length
        self.push()
        if c.locked and self.todo and backlog < 2:  # translate only once decided: never slows a decision
            cid, uid, buf = self.todo.pop(0)
            tr = self.stt(buf, task="translate")  # Whisper
            if tr["lang"] != "en": self.send({"type": "tr", "cid": cid, "id": uid, "en": tr["text"].strip()})

def serve(live, port=8765, mic=None):
    q, clients = queue.Queue(), []
    loop = asyncio.new_event_loop()
    def send(m):
        if m["type"] != "tx" or m["final"]: print(time.strftime("%H:%M:%S"), json.dumps(m, ensure_ascii=False), flush=True)
        for ws in list(clients): asyncio.run_coroutine_threadsafe(ws.send_str(json.dumps(m, ensure_ascii=False)), loop)
    live.send = send
    live.post = lambda r: q.put(("text", r))

    def worker():
        try:
            while True:
                kind, x = q.get()
                if kind == "audio": live.audio(x, q.qsize())
                elif kind == "text": live.result(x)  # acoustic check verdict from its own thread
                elif x["type"] == "dom": live.dom(x)
                elif x["type"] == "cfg": live.enabled = x["enabled"]
                elif x["type"] in ("hangup", "unhang") and hasattr(live, x["type"]): getattr(live, x["type"])()
        except Exception:
            traceback.print_exc(); os._exit(1)  # socket closes -> extension unmutes

    def page(req):  # browsers always send Origin; only the extension and the dashboard may talk to the bridge (no Origin = local client)
        if req.host not in (f"127.0.0.1:{port}", f"localhost:{port}"): return True  # DNS rebinding: another site's name pointed here
        o = req.headers.get("Origin")
        return o is not None and not o.startswith("chrome-extension://") and o not in (f"http://127.0.0.1:{port}", f"http://localhost:{port}")

    async def ws_handler(req):
        if page(req): return web.Response(status=403)
        ws = web.WebSocketResponse(heartbeat=5); await ws.prepare(req)
        clients.clear(); clients.append(ws); live.sent = None; live.push(); print("extension connected", flush=True)
        to16 = Resampler(SR)  # old extension sends 16 kHz and no "rate" message
        async for m in ws:
            if m.type == web.WSMsgType.BINARY:
                for f in to16(np.frombuffer(m.data, np.float32)):
                    if mic: MIC[id(f)] = mic.take(); weakref.finalize(f, MIC.pop, id(f), None)
                    q.put(("audio", f))
            elif m.type == web.WSMsgType.TEXT:
                d = json.loads(m.data)
                if d["type"] == "rate": to16 = Resampler(int(d["rate"])); print("capture rate", d["rate"], flush=True)
                else: q.put(("msg", d))
        print("extension disconnected", flush=True)
        return ws

    async def log(req):  # extension debug log -> ext.log
        if page(req): return web.Response(status=403)
        line = f"{time.strftime('%H:%M:%S')} {(await req.text())[:2000]}"; print("ext:", line, flush=True)
        with open(os.path.join(os.path.dirname(__file__), "ext.log"), "a") as f: f.write(line + "\n")
        return web.Response(text="ok")

    async def dash(req): return web.FileResponse(os.path.join(HERE, "dashboard.html"))
    async def api(req):
        if page(req): return web.Response(status=403)
        return web.json_response(await asyncio.get_running_loop().run_in_executor(None, calls_info))
    async def audio(req):
        f = req.match_info["f"]
        if page(req) or "/" in f or ".." in f or not f.endswith(".wav") or not os.path.isfile(os.path.join(CALLS, f)): return web.Response(status=404)
        return web.FileResponse(os.path.join(CALLS, f))

    threading.Thread(target=worker, daemon=True).start()
    app = web.Application(); app.router.add_get("/", ws_handler); app.router.add_post("/log", log)
    app.router.add_get("/dash", dash); app.router.add_get("/api/calls", api); app.router.add_get("/audio/{f}", audio)
    asyncio.set_event_loop(loop)
    web.run_app(app, host="127.0.0.1", port=port, loop=loop,
                print=lambda *_: print(f"bridge ready on ws://127.0.0.1:{port} · dashboard http://127.0.0.1:{port}/dash", flush=True))
    c = getattr(live, "call", None)  # stopped (Ctrl-C / auto-restart) mid-call: keep what was recorded
    if isinstance(c, dict) and c["saved"] < len(c["rec"]): live._save()

if __name__ == "__main__":
    if not os.path.exists(MEDIA): print("WARNING: media-control not found (brew install media-control); media pause disabled")
    mic = None
    if "--no-mic" not in sys.argv:
        try: mic = MIC_DEV = Mic()
        except Exception as e: print("WARNING: mic recording off:", e, flush=True)
    if "--old" in sys.argv:  # previous decider: Whisper-small + Haiku pool
        print("OLD path: loading Whisper + warming Haiku pool…", flush=True)
        serve(Live(STT("mlx-community/whisper-small-mlx"), Pool(), send=None), mic=mic)
    else:  # default: acoustic policy, Jev alone hangs up (acoustic.py); --any / --rule-only = older rule + Jev policies
        from acoustic import Acoustic, Jev, Transcript, WHISPER
        dis = "rule_only" if "--rule-only" in sys.argv else "any" if "--any" in sys.argv else "jev"
        jev = Jev(); probs, ms = jev.jev("0.0 s since pickup (audio from -1.0 s; times relative to pickup).\nSpeech segments: none.")
        print(f"ACOUSTIC path (disagree={dis}): Jev {'ok' if probs else 'DOWN (rule alone hangs up)' if dis != 'jev' else 'DOWN (no hang-ups until it is back)'} in {ms} ms", flush=True)
        tr = None
        if "--no-transcript" not in sys.argv:  # panel only, never a decision; ~3.5 GB
            print(f"loading {WHISPER} for the panel transcript…", flush=True)
            tr = Transcript(); print(f"Whisper large-v3 loaded + warmed in {tr.load_s:.1f} s", flush=True)
        serve(Acoustic(jev, send=None, pause=pause_media, resume=resume_media, save=save, disagree=dis, transcript=tr), mic=mic)
