"""Unit tests for acoustic.Acoustic (per-call state machine, both disagree flags, re-mute, Jev down/slow, stale verdicts).
No models, no network, no audio output. Run: python3 tests/test_acoustic.py"""
import json, os, sys, threading, time
A = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, A)
import numpy as np
import acoustic
from acoustic import Acoustic, FRAME, SR
from test_fast import FakeVAD, Z

class Stub:
    """jev(state) -> probs from fn(t) (t = seconds since pickup, parsed from the state); ms fixed; sleep=True really sleeps."""
    def __init__(self, fn, ms=300, sleep=False): self.fn, self.ms, self.sleep, self.ts = fn, ms, sleep, []
    def jev(self, st):
        t = float(st.split(" s since")[0]); self.ts.append(t)
        if self.sleep: time.sleep(self.ms / 1000)
        return self.fn(t), self.ms

M = lambda t: {"voicemail": 0.8, "human": 0.1}
HUM = lambda t: {"voicemail": 0.0, "human": 0.95}
NOT = lambda t: {"voicemail": 0.1, "human": 0.5}
DOWN = lambda t: None

def run(fn, speech=(), secs=8, inbound=False, ms=300, disagree="any"):
    out = []; stub = Stub(fn, ms); a = Acoustic(stub, out.append, sim=True, disagree=disagree); a.vad = FakeVAD(list(speech))
    for _ in range(31): a.audio(Z)
    a.dom({"connected": True, "name": "x", "phone": "+441234", "inbound": inbound})
    for _ in range(int(secs * SR / FRAME)): a.audio(Z)
    return a, out, stub

ev = lambda a: [(round(e[0], 1), e[1], e[2]) for e in a.call["log"]]
TALK = [(0.4, 30)]  # machine talking from t = -0.6 s, never pauses

def test_silent_then_voicemail_remutes():
    a, out, _ = run(lambda t: M(t) if t >= 2 else NOT(t), speech=[(2.4, 30)])  # silent, then talk from t = +1.4 (before the 3 s silent pickup)
    e = ev(a)
    assert e[0][1:] == ("unmuted", "disagree: rule not, Jev P(m) 0.80") and abs(e[0][0] - 2.3) < 0.05, e  # disagree=any
    assert e[1][1] == "hangup" and e[1][2].startswith("re-mute + rule + Jev"), e  # rule fires at 1.5 s of speech: t = 3.0
    assert abs(e[1][0] - 3.3) < 0.05, e
    assert [m["state"] for m in out if m["type"] == "state" and m["cid"]] == ["muted", "unmuted", "hangup"]

def test_machine_any_leaks_then_remutes():
    a, _, _ = run(M, speech=TALK)  # Jev machine at t = 0 while rule waits for 1.5 s -> disagreement unmute
    e = ev(a); assert [x[1] for x in e] == ["unmuted", "hangup"] and e[0][2].startswith("disagree: rule not"), e
    assert e[1][2].startswith("re-mute + rule + Jev") and abs(e[1][0] - 1.3) < 0.05, e  # rule at t = 1.0 + 0.3 s Jev

def test_machine_rule_only_stays_muted():
    a, _, _ = run(M, speech=TALK, disagree="rule_only")
    assert ev(a) == [(1.3, "hangup", "rule + Jev P(m) 0.80")], ev(a)

def test_rule_machine_jev_human_unmutes_both_flags():  # side-conversation shape: never hung up, unmuted
    for dis in ("any", "rule_only"):
        a, _, _ = run(HUM, speech=TALK, disagree=dis)
        e = ev(a); assert [x[1] for x in e] == ["unmuted"] and e[0][2].startswith("disagree: rule machine"), (dis, e)

def test_jev_policy_jev_alone_hangs_up_never_leaks():
    a, _, _ = run(M, speech=TALK, disagree="jev")  # Jev machine from the first check: hang up, no disagreement leak
    e = ev(a); assert len(e) == 1 and e[0][1:] == ("hangup", "Jev P(m) 0.80") and e[0][0] < 0.5, e
    a, _, _ = run(DOWN, speech=TALK, disagree="jev"); assert ev(a) == [], ev(a)  # rule says machine, Jev down: nothing
    a, _, _ = run(HUM, speech=TALK, disagree="jev")  # sure human still muted at 2.5 s: unmute
    e = ev(a); assert [x[1:] for x in e] == [("unmuted", "P(human) 0.95")] and abs(e[0][0] - 2.85) < 0.1, e

def test_jev_down_rule_alone_hangs_up_no_disagree_unmute():
    a, _, _ = run(DOWN, speech=TALK)
    assert ev(a) == [(1.3, "hangup", "rule (Jev down)")], ev(a)
    a, _, _ = run(M, speech=TALK, ms=2000)  # Jev slower than 1.5 s counts as down, applied at +1.5 s
    assert ev(a) == [(2.5, "hangup", "rule (Jev down)")], ev(a)
    a, _, _ = run(DOWN, speech=[(0.5, 1.5)])  # 1.0 s first turn, Jev down: nothing decides, stays muted
    assert ev(a) == [], ev(a)

def test_rule_only_p_human_fallback_after_3s():
    sp = [(0.5, 1.5)]  # 1.0 s first turn: too long for the timing rule, not a machine
    a, _, _ = run(HUM, speech=sp); assert ev(a) == [], ev(a)  # "any": never unmuted (the 2 known humans)
    a, _, _ = run(HUM, speech=sp, disagree="rule_only")
    assert ev(a) == [(3.3, "unmuted", "P(human) 0.95")], ev(a)

def test_inbound_no_checks():
    a, _, stub = run(M, speech=TALK, inbound=True)
    assert ev(a) == [(-1.0, "unmuted", "inbound")] and stub.ts == []

def test_checks_every_half_second_until_5s_none_after_hangup():
    _, _, stub = run(NOT, secs=10); assert stub.ts == [x / 2 for x in range(-1, 11)], stub.ts
    _, _, stub = run(M, speech=TALK, disagree="rule_only"); assert max(stub.ts) == 1.0, stub.ts

def test_timing_unmute_greeting():
    a, _, _ = run(NOT, speech=[(1.2, 1.6)])  # "Hello?" 0.2..0.6 s
    assert ev(a) == [(1.4, "unmuted", "timing")], ev(a)

def test_panel_message():
    _, out, _ = run(M, speech=TALK, disagree="rule_only")
    tx = [m for m in out if m["type"] == "tx"]
    assert tx and all(m["id"] == 1000 and m["cid"] == 1 for m in tx)
    assert tx[-1]["text"].startswith("t +1.0 s: rule MACHINE") and "→ hangup" in tx[-1]["text"] and tx[-1]["label"] == "machine", tx[-1]

def live(fn, ms, sleep=True):
    """real threads: post() feeds result() like live.serve's worker queue."""
    out = []; stub = Stub(fn, ms, sleep); a = Acoustic(stub, out.append); a.vad = FakeVAD(TALK)
    lock = threading.Lock(); a.post = lambda r: (lock.acquire(), a.result(r), lock.release())
    def feed(n):
        worst = 0
        for _ in range(n):
            t = time.perf_counter()
            with lock: a.audio(Z)
            worst = max(worst, time.perf_counter() - t)
        return worst
    return a, out, stub, lock, feed

def test_live_audio_never_blocks_and_jev_timeout():
    a, out, stub, lock, feed = live(M, 3000)  # Jev hangs 3 s -> rule alone after 1.5 s
    feed(31)
    with lock: a.dom({"connected": False, "name": "", "phone": ""}); a.dom({"connected": True, "name": "x", "phone": "", "inbound": False})
    worst = feed(int(3 * SR / FRAME)); assert worst < 0.05, worst
    time.sleep(1.8)
    assert a.call["state"] == "hangup" and a.call["log"][-1][2] == "rule (Jev down)", a.call["log"]

def test_live_stale_verdicts_dropped():
    a, out, stub, lock, feed = live(M, 600)
    feed(31)
    with lock: a.dom({"connected": True, "name": "a", "phone": "", "inbound": False})
    feed(int(1.5 * SR / FRAME))  # checks for call 1 in flight
    with lock: a.dom({"connected": True, "name": "b", "phone": "", "inbound": False})  # name change: new call
    time.sleep(1.0)
    assert a.cid == 2 and a.call["log"] == [], a.call["log"]  # call 1's verdicts must not touch call 2
    assert not [m for m in out if m["type"] == "tx" and m["cid"] == 2]

def test_rule_matches_reference():
    sys.path.insert(0, os.path.join(A, "research", "jev_no_asr")); os.chdir(os.path.join(A, "research", "jev_no_asr"))
    import combo
    rows = [json.loads(l) for l in open("features.jsonl")]
    assert all(bool(combo.rule(d)) == bool(acoustic.rule(d)) for d in rows), "rule differs from combo.rule"

class Whisper:  # stub bridge.STT: answers {lang: text} by forced language (None = auto); sleeps `s` s per call
    def __init__(self, auto=("hello there", "en"), s=0.0): self.auto, self.s, self.calls = auto, s, []
    def __call__(self, audio, task="transcribe", language=None):
        self.calls.append(language); time.sleep(self.s)
        text, lang = self.auto if language is None else (f"forced {language}", language)
        return {"text": text, "lang": lang, "no_speech": 0.0, "logprob": -0.2, "cr": 1.2}

UTT = [(0.4, 1.2), (2.0, 3.6), (4.2, 6.0), (6.6, 8.0)]  # four utterances with >= 0.6 s pauses

def run_tr(whisper, speech=UTT, secs=8, phone="+441234", fn=M, sim=True):
    out = []; tr = acoustic.Transcript(stt=whisper)
    a = Acoustic(Stub(fn), out.append, sim=sim, transcript=tr); a.vad = FakeVAD(list(speech))
    for _ in range(31): a.audio(Z)
    a.dom({"connected": True, "name": "x", "phone": phone, "inbound": False})
    t = time.perf_counter(); worst = 0
    for _ in range(int(secs * SR / FRAME)):
        t1 = time.perf_counter(); a.audio(Z); worst = max(worst, time.perf_counter() - t1)
    return a, out, tr, time.perf_counter() - t, worst

def test_transcript_slow_whisper_never_delays_decisions():
    base, _, _ = run(M, speech=UTT, secs=8)
    a, out, tr, wall, worst = run_tr(Whisper(s=3.0))  # 3 s per utterance
    assert a.call["log"] == base.call["log"], (a.call["log"], base.call["log"])  # same decisions, same times
    assert wall < 2.0 and worst < 0.05, (wall, worst)  # audio loop never waited for Whisper
    time.sleep(3.3)
    assert [m["text"] for m in out if m["type"] == "tx" and m.get("final")] == ["hello there"]  # first done; rest still queued

def test_transcript_tx_lines():
    a, out, tr, _, _ = run_tr(Whisper(), fn=NOT)
    time.sleep(0.3); tx = [m for m in out if m["type"] == "tx" and m.get("final")]
    assert [(m["id"], m["text"], m["lang"]) for m in tx] == [(1001 + i, "hello there", "en") for i in range(4)], tx
    assert all(m["cid"] == 1 for m in tx) and not any(m["type"] == "tr" for m in out)  # no translation

def test_transcript_language_restricted_rerun():
    w = Whisper(auto=("konnichiwa", "ja")); run_tr(w, phone="+447700900000", speech=UTT[:1], secs=2); time.sleep(0.2)
    assert w.calls == [None, "en"], w.calls  # off the UK set (en, fr) -> forced to en
    w = Whisper(auto=("bonjour", "fr")); run_tr(w, phone="+15145550000", speech=UTT[:1], secs=2); time.sleep(0.2)
    assert w.calls == [None], w.calls  # fr is allowed for +1 (CA)
    w = Whisper(auto=("hallo", "nl")); run_tr(w, phone="+4917600000", speech=UTT[:1], secs=2); time.sleep(0.2)
    assert w.calls == [None, "de"], w.calls  # nl not in de's set (de, en, fr)

def test_transcript_hallucination_filtered():
    _, out, _, _, _ = run_tr(Whisper(auto=("Thank you.", "en")), speech=UTT[:1], secs=2); time.sleep(0.2)
    assert not [m for m in out if m["type"] == "tx" and m.get("final")]

def test_transcript_backlog_dropped():
    old = acoustic.MAX_AGE; acoustic.MAX_AGE = 0.5
    try:
        _, out, tr, _, _ = run_tr(Whisper(s=0.4), fn=NOT); time.sleep(1.5)
        assert tr.dropped >= 1 and len([m for m in out if m["type"] == "tx" and m.get("final")]) <= 2, tr.dropped
    finally: acoustic.MAX_AGE = old

if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    ts = [(k, v) for k, v in list(globals().items()) if k.startswith("test_")]
    ok = 0
    for k, v in ts:
        try: v(); ok += 1; print("ok  ", k)
        except AssertionError as e: print("FAIL", k, e)
    print(f"{ok}/{len(ts)} pass"); sys.exit(ok != len(ts))

def test_jev_policy_dead_capture_beats_human_verdict():
    out = []; a = Acoustic(Stub(HUM), out.append, sim=True, disagree="jev"); a.vad = FakeVAD([])
    a.dom({"connected": True, "name": "x", "phone": "+441234", "inbound": False})
    for _ in range(int(5 * SR / FRAME)): a.audio(np.zeros_like(Z))
    assert a.call["checks"] and ev(a) == [], ev(a)
