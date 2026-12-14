"""Fast unmute: Silero VAD timing rule. A person says a short greeting (or nothing) and waits; a machine talks on.

Feed one Silero speech probability per 512-sample frame (32 ms @ 16 kHz), starting with the 1 s pre-roll
before "Call connected". feed() returns True exactly once, at the frame where the call should be unmuted.
It never hangs up: hang-ups (and re-mutes after an unmute) stay with the text pipeline.
"""
F = 0.032

class FastUnmute:
    def __init__(self, thr=0.7, gap=0.8, smax=0.8, tsil=0.8, tmax=3.0, preroll=1.0):
        self.thr, self.gap, self.smax, self.tsil, self.tmax = thr, gap, smax, tsil, tmax
        self.t, self.tot, self.sil, self.done = -preroll, 0.0, 0.0, False  # t: seconds from "Call connected"

    def feed(self, p):
        self.t += F
        if self.done or self.t > self.tmax: return False
        if p > self.thr: self.tot += F; self.sil = 0.0
        else: self.sil += F
        greeting_then_pause = 0 < self.tot <= self.smax and self.sil >= self.gap
        silent_pickup = self.tot == 0 and self.t >= self.tsil
        self.done = greeting_then_pause or silent_pickup
        return self.done

if __name__ == "__main__":  # self-check
    def run(ps, **kw):
        r = FastUnmute(**kw)
        return next((round(r.t, 3) for p in ps if r.feed(p)), None)
    sp, si = lambda s: [0.9] * round(s / F), lambda s: [0.1] * round(s / F)
    assert run(si(1.0) + sp(0.4) + si(1.0)) == 1.176  # "Hello?" at 0 s, unmute at 0.4 + 0.8
    assert run(si(1.0) + sp(3.0)) is None  # machine talking from connect
    assert abs(run(si(2.0)) - 0.8) < F  # silent pickup
    assert run(sp(0.5) + si(0.3) + sp(0.5) + si(3)) is None  # 1.0 s of speech > smax
    print("ok")
