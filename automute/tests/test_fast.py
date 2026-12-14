"""Unit tests for fast.Fast, the shared call base (call-split fix, pre-roll, inbound, timing unmute, media pause) and the old
path's call handling. No models, no network, no audio output. Run: python3 tests/test_fast.py"""
import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np
from fast import Fast, FRAME, SR

class FakeVAD:  # speech probability per frame from a schedule (seconds from pre-roll start)
    def __init__(self, speech): self.speech, self.i = speech, 0
    def reset(self): self.i = 0
    def __call__(self, f):
        t = self.i * FRAME / SR; self.i += 1
        return 0.9 if any(a <= t < b for a, b in self.speech) else 0.1

Z = np.full(FRAME, 1e-4, np.float32)  # a quiet line: never exact zeros (those mean a dead capture)
def run(secs=6, speech=(), inbound=False, phone="+33612345678", **kw):
    out = []; f = Fast(out.append, sim=True, **kw); f.vad = FakeVAD(list(speech))
    for _ in range(31): f.audio(Z)  # 1 s pre-roll before "Call connected"
    f.dom({"connected": True, "name": "x", "phone": phone, "inbound": inbound})
    for _ in range(int(secs * SR / FRAME)): f.audio(Z)
    return f, out

ev = lambda f: [(e[1], e[2]) for e in f.call["log"]]
TALK = [(0.5, 20)]  # continuous speech: the timing rule never fires

def test_inbound_unmuted():
    f, out = run(inbound=True, speech=TALK)
    assert ev(f) == [("unmuted", "inbound")]

def test_silent_pickup_timing_unmute():
    f, _ = run(); assert ev(f) == [("unmuted", "timing")] and abs(f.call["log"][0][0] - 2.0) < 0.04, f.call["log"]

def test_dead_capture_exact_zeros_never_timing_unmutes():
    out = []; f = Fast(out.append, sim=True); f.vad = FakeVAD([])
    f.dom({"connected": True, "name": "x", "phone": "+1", "inbound": False})
    for _ in range(110): f.audio(np.zeros(FRAME, np.float32))
    assert f.call["state"] == "muted" and ev(f) == []

def test_talking_never_unmutes_on_its_own():
    f, _ = run(speech=TALK); assert ev(f) == []

def test_greeting_then_pause_unmutes_on_timing():
    f, _ = run(speech=[(1.0, 1.4)])
    assert ev(f)[0] == ("unmuted", "timing") and abs(f.call["log"][0][0] - 1.2) < 0.05, f.call["log"]

def test_unmute_pauses_media_once_and_respects_enabled():
    paused = []
    out = []; f = Fast(out.append, pause=lambda: paused.append(1), sim=True); f.vad = FakeVAD([])
    f.dom({"connected": True, "name": "x", "phone": "+1", "inbound": False})
    for _ in range(110): f.audio(Z)
    time.sleep(0.1); assert paused == [1]

def test_key0_hangup_resumes_media_while_call_stays_connected():
    resumed = []; f = Fast(lambda m: None, pause=lambda: True, resume=lambda: resumed.append(1), sim=True); f.vad = FakeVAD([])
    f.hangup()  # no call yet: ignored
    f.dom({"connected": True, "name": "x", "phone": "+1", "inbound": False}); feed(f, 3.5)
    f.hangup(); f.hangup(); time.sleep(0.1)
    assert f.connected and f.call["state"] == "hangup" and ev(f)[1:] == [("hangup", "key 0")] and resumed == [1]
    f.unhang(); assert (f.call["state"], f.call["why"]) == ("unmuted", "key 0 gave up")
    g = Fast(lambda m: None, sim=True); g.vad = FakeVAD([]); g.dom({"connected": True, "name": "y", "phone": "+1", "inbound": False})
    g.hangup(); feed(g, 10); g.unhang(); assert g.call["state"] == "unmuted"  # key 0 before the timing unmute
    f._set("hangup", "machine"); f.unhang(); assert f.call["state"] == "hangup"  # a real verdict stays

def test_resumes_only_what_it_paused_when_call_ends():
    for playing in (True, False):
        resumed = []; f = Fast(lambda m: None, pause=lambda: playing, resume=lambda: resumed.append(1), sim=True); f.vad = FakeVAD([])
        f.dom({"connected": True, "name": "x", "phone": "+1", "inbound": False})
        for _ in range(110): f.audio(Z)
        time.sleep(0.1); assert f.call["state"] == "unmuted" and resumed == []
        f.dom({"connected": False, "name": "x", "phone": "+1", "inbound": False})
        for _ in range(80): f.audio(Z)  # past the rejoin window: "no call"
        f.push(); time.sleep(0.1); assert resumed == ([1] if playing else []), (playing, resumed)

def test_slow_pause_then_hangup_still_resumes_after():
    log = []; f = Fast(lambda m: None, pause=lambda: (time.sleep(0.3), log.append("pause"), True)[2], resume=lambda: log.append("resume"), sim=True)
    f.vad = FakeVAD([]); f.dom({"connected": True, "name": "x", "phone": "+1", "inbound": False})
    for _ in range(110): f.audio(Z)
    f._set("hangup", "machine"); f.push()  # verdict lands while media-control is still pausing
    time.sleep(0.5); assert log == ["pause", "resume"], log

def feed(f, secs):
    for _ in range(int(secs * SR / FRAME)): f.audio(Z)

def test_phone_vanishes_mid_call_no_reset_no_mute():
    """Lead K 2026-11-27: phone left the DOM mid-call while the person talked; must stay the same live call."""
    saved, out = [], []
    f = Fast(out.append, sim=True, save=lambda k, r, m=None: saved.append((k, len(r)))); f.vad = FakeVAD([])
    feed(f, 1); f.dom({"connected": True, "name": "Lead A", "phone": "+31600000001", "inbound": False}); feed(f, 3.5)
    assert f.call["state"] == "unmuted"; cid, n_rec = f.cid, len(f.call["rec"])
    f.dom({"connected": True, "name": "Lead A", "phone": "", "inbound": False}); feed(f, 3)
    assert f.cid == cid and f.call["state"] == "unmuted" and len(f.call["log"]) == 1 and saved == []
    assert len(f.call["rec"]) > n_rec and f.key == "Lead A|"  # End call key follows the DOM
    f.dom({"connected": True, "name": "Lead A", "phone": "+31600000001", "inbound": False}); feed(f, 1)
    assert f.cid == cid and [m["state"] for m in out if m["type"] == "state" and m["cid"]] == ["muted", "unmuted"]

def test_phone_changes_mid_call_same_call():
    f, out = run(secs=2, speech=TALK)
    cid = f.cid; f.dom({"connected": True, "name": "x", "phone": "+4917612345", "inbound": False}); feed(f, 2)
    assert f.cid == cid and f.call["lang"] == "fr"

def test_status_flicker_rejoins_same_call():
    """Lead C 2026-11-27: same key, "Call connected" dropped and came back at once -> one call, one recording."""
    saved, out = [], []
    f = Fast(out.append, sim=True, save=lambda k, r, m=None: saved.append(len(r))); f.vad = FakeVAD([])
    d = {"connected": True, "name": "Lead B", "phone": "+15550000002", "inbound": False}
    feed(f, 1); f.dom(d); feed(f, 3.5); assert f.call["state"] == "unmuted"
    cid = f.cid; f.dom({**d, "connected": False}); feed(f, 0.5); f.dom(d); feed(f, 1)
    assert f.cid == cid and f.call["state"] == "unmuted" and saved == []
    assert [m["state"] for m in out if m["type"] == "state" and m["cid"]] == ["muted", "unmuted"]  # no mute blip, no second chime
    f.dom({**d, "connected": False}); feed(f, 2)
    assert len(saved) == 1 and saved[0] == len(f.call["rec"])  # one file with the whole call
    assert out[-1]["state"] == "muted" and out[-1]["why"] == "no call"

def test_real_redial_same_name_is_new_call():
    f, out = run(secs=2)
    cid = f.cid; f.dom({"connected": False, "name": "x", "phone": "+33612345678"}); feed(f, 4)
    f.dom({"connected": True, "name": "x", "phone": "+33612345678", "inbound": False}); feed(f, 0.3)
    assert f.cid == cid + 1 and f.call["state"] == "muted"

def test_name_change_while_connected_is_new_call():
    saved = []
    f = Fast(lambda m: None, sim=True, save=lambda k, r, m=None: saved.append(k)); f.vad = FakeVAD([])
    f.dom({"connected": True, "name": "a", "phone": "+44", "inbound": False}); feed(f, 1)
    f.dom({"connected": True, "name": "b", "phone": "+44", "inbound": False}); feed(f, 0.3)
    assert f.cid == 2 and saved == ["a|+44"] and f.call["state"] == "muted"

def test_old_path_phone_vanishes_no_reset():
    import live
    lv = live.Live(stt=None, pool=None, send=lambda m: None, pause=lambda: None)
    live.save = lambda k, r: None
    lv.dom({"connected": True, "name": "Lead C", "phone": "+31600000001"})
    for _ in range(40): lv.audio(Z)
    call = lv.call; lv.dom({"connected": True, "name": "Lead C", "phone": ""})
    assert lv.call is call and lv.cid == 1 and lv.key == "Lead C|"
    lv.dom({"connected": True, "name": "Other", "phone": ""}); assert lv.cid == 2

def test_restart_mid_call_unmutes_and_never_judges():
    """Bridge (re)started while a call is already connected: its start is unknown, so unmute and skip all checks."""
    sent = []; f = Fast(sent.append); f.vad = FakeVAD([]); f.push()
    assert sent[-1]["state"] == "unmuted", "before the first DOM update the tab must not be muted"
    f.dom({"connected": True, "name": "a", "phone": "+44"}); assert f.call["state"] == "unmuted" and f.call["inbound"]
    g = Fast(lambda m: None); g.vad = FakeVAD([])  # normal start: first DOM update is between calls
    g.dom({"connected": False, "name": "", "phone": ""}); g.dom({"connected": True, "name": "a", "phone": "+44"})
    assert g.call["state"] == "muted"

if __name__ == "__main__":
    fails = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            try: fn(); print("ok  ", name)
            except Exception as e: fails += 1; print("FAIL", name, repr(e))
    sys.exit(fails)
