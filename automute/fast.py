"""Shared call base for the live deciders: dialer DOM -> calls (call-split fix: phone changes and status flickers
continue the call), pre-roll, inbound, per-call recording, state push + media pause, Silero VAD timing unmute (FastUnmute).
acoustic.Acoustic subclasses this and adds the hang-up / re-mute checks and the panel transcript."""
import collections, concurrent.futures, threading, time
from bridge import VAD, FRAME, SR, REJOIN, same_call
F = FRAME / SR  # 32 ms frame

# phone country code -> language (copied from research/asr_bench/clips.py)
CC = {"1": "en", "44": "en", "353": "en", "61": "en", "49": "de", "43": "de", "41": "de", "31": "nl", "32": "nl",
      "33": "fr", "352": "fr", "34": "es", "52": "es", "39": "it", "351": "pt", "55": "pt", "46": "sv", "45": "da",
      "47": "no", "48": "pl", "420": "cs", "354": "is", "358": "fi", "971": "ar", "966": "ar"}

def phone_lang(phone):
    d = "".join(c for c in phone if c.isdigit())
    return next((CC[d[:n]] for n in (3, 2, 1) if d[:n] in CC), None)

class FastUnmute:
    """Timing unmute (copied from research/fast_unmute/rule.py): a person says a short greeting (or nothing) and waits;
    a machine talks on. Feed one Silero speech probability per 32 ms frame, starting with the 1 s pre-roll before
    "Call connected". feed() returns True exactly once, at the frame where the call should be unmuted. Never hangs up."""
    def __init__(self, thr=0.7, gap=0.8, smax=0.8, tsil=2.0, tmax=3.0, preroll=1.0):  # tsil 0.8 -> 2.0 s (user, 2026-11-30; 3.0 never unmuted 3/41 humans in replay)
        self.thr, self.gap, self.smax, self.tsil, self.tmax = thr, gap, smax, tsil, tmax
        self.t, self.tot, self.sil, self.done = -preroll, 0.0, 0.0, False  # t: seconds from "Call connected"

    def feed(self, p):
        self.t += F
        if self.done or self.t > max(self.tmax, self.tsil) + F: return False  # + F: t steps by 32 ms and may never equal 3.0 exactly
        if p > self.thr: self.tot += F; self.sil = 0.0
        else: self.sil += F
        greeting_then_pause = 0 < self.tot <= self.smax and self.sil >= self.gap
        silent_pickup = self.tot == 0 and self.t >= self.tsil
        self.done = greeting_then_pause or silent_pickup
        return self.done

class Fast:
    """dom()/audio()/push() like live.Live. Subclasses override _frame() (call it for the timing unmute) and result()."""
    def __init__(self, send, pause=lambda: None, save=lambda k, r, m=None: None, sim=False, resume=lambda: None):
        self.send, self.pause, self.save, self.sim, self.resume, self.paused = send, pause, save, sim, resume, False
        self.media = concurrent.futures.ThreadPoolExecutor(1)
        self.vad, self.post, self.enabled, self.sent = VAD(), None, True, None
        self.call, self.key, self.connected, self.cid, self.t, self.ended, self.gap = None, None, False, 0, 0.0, -1e9, 0
        self.pre = collections.deque(maxlen=int(1.0 * SR / FRAME))  # last 1 s before "Call connected"
        self.pending = []  # sim: (arrival t, result)
        self.fresh = not sim  # live only: no DOM update seen yet: a call already connected then predates this process

    # ---------- dialer DOM ----------
    def dom(self, d):
        name, phone, c = d.get("name", ""), d.get("phone", ""), self.call
        cont = d["connected"] and same_call(c and c["name"], name, self.connected, self.t - self.ended)
        if cont:  # same call: phone appeared/vanished, or a short status flicker; never reset, never re-mute
            self.key = f"{name}|{phone}"  # content.js clicks End call only if this matches the call on screen
            c["lang"] = c["lang"] or phone_lang(phone)
            if not self.connected:  # rejoin: the frames heard during the flicker belong to the call
                gap = list(self.pre)[len(self.pre) - min(self.gap, len(self.pre)):]; self.pre.clear()
                self.connected = True
                for f in gap: self._frame(f)
        elif d["connected"]:  # new call
            if c and c["saved"] < len(c["rec"]): self._save()  # old call is over
            self.cid += 1; self.key = f"{name}|{phone}"
            pre = list(self.pre); self.pre.clear()
            self.call = c = {"cid": self.cid, "name": name, "t0": self.t, "state": "muted", "why": "", "inbound": bool(d.get("inbound")),
                             "lang": phone_lang(phone), "rule": FastUnmute(preroll=len(pre) * FRAME / SR),
                             "rec": [], "saved": 0, "n": 0, "shown": 0, "log": [], "pre_s": len(pre) * FRAME / SR, "checks": []}
            self.vad.reset(); self.pending = []; self.connected = True
            if self.fresh: c["inbound"] = True; self._set("unmuted", "bridge restarted mid-call")  # unknown start: never judge it
            elif c["inbound"]: self._set("unmuted", "inbound")
            for f in pre: self._frame(f)
        elif self.connected: self.ended, self.gap = self.t, 0  # keep self.call: it may rejoin within REJOIN s
        if d["connected"] and d.get("inbound") and c["state"] == "muted": c["inbound"] = True; self._set("unmuted", "inbound")
        self.connected, self.fresh = d["connected"], False; self.push()

    def hangup(self):  # key 0: the user hung up, even while End call is still greyed out
        c = self.call
        if c and self.connected and c["state"] != "hangup": self._set("hangup", "key 0"); self.push()

    def unhang(self):  # key 0 gave up and the call is still up: unmute, the timing rule may already be spent
        c = self.call
        if c and self.connected and c["state"] == "hangup" and c["why"] == "key 0": self._set("unmuted", "key 0 gave up"); self.push()

    def _save(self):
        c = self.call  # meta: wav position of "Call connected" + state changes/checks in s from it (dashboard markers)
        meta = {"cid": c["cid"], "name": c["name"], "inbound": c["inbound"], "lang": c["lang"], "connect_s": c["pre_s"] if not c["saved"] else None,
                "log": c["log"], "checks": c["checks"]}
        self.save(self.key, c["rec"][c["saved"]:], meta); c["saved"] = len(c["rec"])

    def push(self):
        # a dropped "Call connected" keeps its state for REJOIN s: a status flicker mustn't mute a live call or re-chime
        c = self.call if self.connected or self.t - self.ended <= REJOIN else None
        st, why = (c["state"], c["why"]) if c else ("unmuted" if self.fresh else "muted", "no call")  # fresh: a call may be live, don't mute it
        if (st, self.cid) == self.sent: return
        self.sent = (st, self.cid)
        self.send({"type": "state", "state": st, "why": why, "key": self.key, "cid": self.cid})
        # one worker, in order: back-to-back calls can't resume the movie over a live call or lose a pending resume
        if st == "unmuted" and self.enabled and c: self.media.submit(self._pause)
        else: self.media.submit(self._resume)  # muted again / hung up / call over

    def _pause(self): self.paused = bool(self.pause()) or self.paused  # resume later only what we paused
    def _resume(self):
        if self.paused: self.paused = False; self.resume()

    def _set(self, state, why):
        c = self.call; c["state"], c["why"] = state, why
        c["log"].append((round(c["rule"].t, 2), state, why))

    # ---------- audio ----------
    def audio(self, frame, backlog=0):
        self.t += FRAME / SR
        if not self.connected:
            self.pre.append(frame); self.gap += 1
            c = self.call  # save once it can no longer rejoin, so a status flicker doesn't split the recording
            if c and c["saved"] < len(c["rec"]) and self.t - self.ended > REJOIN: self._save()
            self.push(); return
        self._frame(frame)

    def _timing(self, c, frame):
        """Timing unmute, unless the call side has been exact zeros since connect: a dead tab capture, not a quiet line
        (2026-12-01 15:18: a stale capture after a Maestro reload unmuted every call at 2 s as a 'silent pickup')."""
        if c.get("audio"): self._set("unmuted", "timing")
        else: print(f"  call {c['cid']}: no call audio at all (capture dead? reload Maestro + click the icon): staying muted", flush=True)

    def _frame(self, frame):
        c = self.call; c["rec"].append(frame); c["audio"] = c.get("audio") or bool(frame.any())
        t = time.perf_counter(); p = self.vad(frame); self.vad_ms = (time.perf_counter() - t) * 1000
        if c["rule"].feed(p) and c["state"] == "muted": self._timing(c, frame)
        while self.pending and self.pending[0][0] <= c["rule"].t: self.result(self.pending.pop(0)[1])
        self.push()

    def result(self, r): pass  # subclasses apply their verdicts here
