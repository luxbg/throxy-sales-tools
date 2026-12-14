"""Pick example calls from policy_user.jsonl and write examples.json (audio as base64 mp3, first 9 s of file = t -1..8)
for the listening artifact. Run from jev_no_asr/: python3 listen/build.py"""
import base64, json, subprocess, sys
from pathlib import Path
import numpy as np
HERE = Path(__file__).parent; J = HERE.parent; A = J.parent
sys.path.insert(0, str(J))
SR = 16000
MID = set(json.load(open(A / "e2e/midcall_files.json")))  # recordings that start mid-call (bridge split the call)
P = [r for r in map(json.loads, open(J / "policy_user.jsonl")) if r["file"][9:15] < "202500" and "Rokhaya" not in r["file"] and r["file"] not in MID]  # skip the clicky 20:25-20:39 capture
F = {}
for d in map(json.loads, open(J / "features.jsonl")): F[(d["file"], d["t"])] = d

def wav(f):
    import wave
    with wave.open(str(A.parent / "live_calls" / f)) as w: return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768

def mp3(a):
    pcm = (np.clip(a, -1, 1) * 32767).astype(np.int16).tobytes()
    b = subprocess.run(["/opt/homebrew/bin/ffmpeg", "-loglevel", "error", "-f", "s16le", "-ar", str(SR), "-ac", "1", "-i", "-", "-b:a", "48k", "-f", "mp3", "-"],
                       input=pcm, capture_output=True, check=True).stdout
    return "data:audio/mpeg;base64," + base64.b64encode(b).decode()

def name(f): return f[16:].split("_")[0].replace("-", " ")

def item(r, title, why):
    a = wav(r["file"])[: 9 * SR]
    last = max((F[k] for k in F if k[0] == r["file"] and k[1] <= 8), key=lambda d: d["t"], default=None)
    checks = [{**c, "state": F.get((r["file"], c["t"]), {}).get("state", "")} for c in r["checks"]]
    return {"title": title, "why": why, "who": name(r["file"]), "label": r["label"], "sub": r["sub"], "part": r["part"],
            "dur": round(len(a) / SR - 1, 2), "segs": last["segs"] if last else [], "checks": checks,
            "unmute_t": r["unmute_t"], "hangup_t": r["hangup_t"], "final": r["final_action"], "heard": r["machine_heard_s"], "audio": mp3(a)}

by = lambda lab, act, sub=None: [r for r in P if r["label"] == lab and r["final_action"] == act and (sub is None or r["sub"] == sub)]
hum = sorted(by("human", "unmute"), key=lambda r: r["unmute_t"])
ex = []
ex.append(item(hum[0], "Human, unmuted fast", "Short greeting, then a pause. The timing rule unmutes right away."))
ex.append(item(hum[len(hum) // 2], "Human, typical", "Median human unmute time."))
ex.append(item(hum[-1], "Human, slowest unmute", "The slowest human in the data."))
near = next(r for r in P if "172511" in r["file"])
ex.append(item(near, "Human, closest call", "Silent until 3.5 s, then 1.44 s of talk with no pause: the rule fires at 1.5 s. Already unmuted, so no harm here."))
for r in by("human", "muted")[:1]:
    ex.append(item(r, "Human, never unmuted (miss)", "First turn too long for the timing rule, and the two rules never disagree, so nothing unmutes it. A P(human) fallback fixes this."))
vm = sorted(by("machine", "hangup", "voicemail"), key=lambda r: r["hangup_t"])
ex.append(item(vm[0], "Voicemail, hung up while muted", "Both rules agree early. You hear nothing."))
ex.append(item(vm[len(vm) // 2], "Voicemail, hung up while muted (typical)", "Typical hang-up time for a voicemail."))
blip = sorted((r for r in by("machine", "unmute+hangup", "voicemail") if r["machine_heard_s"] > 0), key=lambda r: r["machine_heard_s"])
ex.append(item(blip[len(blip) // 2], "Voicemail, disagreement blip", "Jev says machine before the rule does. They disagree, so it unmutes; then both agree and it re-mutes and hangs up. This is the leak your policy adds."))
leak = sorted((r for r in by("machine", "unmute", "voicemail") if r["machine_heard_s"] > 0), key=lambda r: -r["machine_heard_s"])
ex.append(item(leak[0], "Voicemail, leaked (never re-muted)", "Starts like a person: a short phrase, then a pause. Sound alone can't tell it from 'Hello?'."))
ex.append(item(by("machine", "hangup", "screener")[0], "Call screener, hung up", "Screener speaks continuously from pickup."))
ex.append(item(by("machine", "muted", "screener")[0], "Call screener, kept muted", "Never unmuted, and the call ended before a hang-up."))
ex.append(item(by("machine", "hangup", "carrier")[0], "Carrier message, hung up", ""))
ex.append(item(by("machine", "hangup", "ivr")[0], "Phone menu, hung up", ""))

# synthetic side-conversation: rebuild case 1 from sidecar.jsonl (same construction as sidecar.py)
from sidecar import human_speech
sc = json.loads(open(J / "sidecar.jsonl").readline())
sp = human_speech(sc["src"])[: int(sc["L"] * SR)]
a = np.zeros(int(8 * SR), np.float32); s0 = int((1 + sc["off"]) * SR); a[s0: s0 + len(sp)] = sp
checks, act, un, hu = [], None, None, None
for c in sc["checks"]:
    t = c["n"] - 1; rm = c["rule"]; jm = (c["jev_pm"] or 0) >= 0.5
    a_ = "hangup" if rm and jm else "unmute" if rm != jm else None
    if a_ == "unmute" and un is None and hu is None: un = t
    if a_ == "hangup" and hu is None: hu = t
    checks.append({"t": t, "rule_says": "machine" if rm else "not machine", "jev_choice": "machine-ish" if jm else "not machine",
                   "jev_probs": {"P(machine)": round(c["jev_pm"] or 0, 2)}, "action": a_, "state": ""})
ex.append({"title": "Synthetic: person still talking to someone else", "why": f"Real human speech from one call joined into {sc['L']} s with no pause (built, not a real call). Both rules read it as a recording and hang up.",
           "who": "synthetic", "label": "human", "sub": "side-conversation", "part": "synthetic", "dur": 7.0,
           "segs": [[sc["off"], round(sc["off"] + sc["speech_used"], 2)]], "checks": checks, "unmute_t": un, "hangup_t": hu,
           "final": "unmute+hangup" if un is not None and hu is not None else "hangup" if hu is not None else "unmute", "heard": None, "audio": mp3(a)})
json.dump(ex, open(HERE / "examples.json", "w"), ensure_ascii=False)
for e in ex: print(f"{e['title'][:40]:40} {e['who'][:22]:22} final={e['final']} unmute={e['unmute_t']} hangup={e['hangup_t']} checks={len(e['checks'])}")
