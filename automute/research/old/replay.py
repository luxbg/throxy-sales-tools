"""Replay the recorded shift through the automute pipeline, call by call, and report decisions vs labels.
Simulated clock by default (STT and Haiku run for real; their measured time advances a busy-until clock, so a
check that is still running delays the next one exactly as live). --realtime paces audio to the wall clock.
Phase 2: no extension, nothing is clicked; 'hangup' means 'would hang up'."""
import argparse, json, statistics, subprocess, time
from pathlib import Path
import numpy as np
import sys; sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # repo root: bridge
from bridge import Segmenter, STT, Pool, Call, clean, greeting, SR, FRAME

HERE, STUDY = Path(__file__).parent, Path(__file__).resolve().parents[3] / "shift-study"
sec = lambda t: (lambda h, m, s: int(h) * 3600 + int(m) * 60 + float(s))(*t.split(":"))

def load_shift(kind="call"):
    """All *-call.caf files on one timeline. Returns (audio, t0 in seconds of day)."""
    files = sorted((STUDY / "audio").glob(f"*-{kind}.caf"))
    t0 = sec(":".join([files[0].stem[9:11], files[0].stem[11:13], files[0].stem[13:15]]))
    parts = []
    for f in files:
        st = sec(":".join([f.stem[9:11], f.stem[11:13], f.stem[13:15]])) - t0
        raw = subprocess.run(["/opt/homebrew/bin/ffmpeg", "-loglevel", "error", "-i", str(f), "-ac", "1", "-ar", str(SR),
                              "-f", "f32le", "-"], capture_output=True, check=True).stdout
        parts.append((st, np.frombuffer(raw, np.float32)))
    out = np.zeros(int((parts[-1][0] * SR) + len(parts[-1][1])), np.float32)
    for st, a in parts: out[int(st * SR): int(st * SR) + len(a)] = a
    return out, t0

def run_call(c, audio, t0, stt, pool, realtime):
    a, b = sec(c["connect"]) - t0, sec(c["end"]) - t0
    call, seg, busy, checks = Call(a, c["inbound"], c["id"]), Segmenter(), a, []
    wall0 = time.time()
    for i in range(int(a * SR), min(int(b * SR), len(audio)) - FRAME, FRAME):
        if call.locked: break
        t = (i + FRAME) / SR
        if realtime: time.sleep(max(0, wall0 + (t - a) - time.time()))
        for kind, et, buf in seg.feed(audio[i:i + FRAME], t):
            if kind == "sound": call.sound(et); continue
            final = kind == "final"
            if not final and et < busy: continue  # still busy with the previous check: skip this partial
            start = max(et, busy)
            s0 = time.perf_counter(); r = stt(buf); stt_s = time.perf_counter() - s0
            text = clean(r)
            if not text:
                busy = start + stt_s; checks.append({"t": round(start - a, 2), "kind": kind, "raw": r["text"], "filtered": True}); continue
            if final and greeting(text): label, conf, llm_s = "human", 1.0, 0.0  # fast path: no LLM
            else:
                l0 = time.perf_counter(); label, conf, _ = pool.classify(call.snapshot(text, start, et)); llm_s = time.perf_counter() - l0
            busy = start + stt_s + llm_s
            act = call.decide(text, label, conf, final, busy)
            speech_end = et - seg.tail if final else et
            checks.append({"t": round(start - a, 2), "kind": kind, "lang": r["lang"], "text": text, "label": label,
                           "conf": conf, "act": act, "stt_ms": round(stt_s * 1000), "llm_ms": round(llm_s * 1000),
                           "lat_ms": round((busy - speech_end) * 1000)})
            if final and not call.locked: call.utts.append(text)
            if call.locked: break
        call.tick(t)
    final_state = {"muted": "stay muted", "unmuted": "unmute", "hangup": "hang up"}[call.state]
    ev = call.events[-1] if call.events else None
    return {"id": c["id"], "phone": c["phone"], "dur": round(b - a, 1), "inbound": c["inbound"], "action": final_state,
            "why": call.why, "at": round(ev[0] - a, 2) if ev else None, "checks": checks}

def report(results, labels):
    L = {l["id"]: l for l in labels}
    MUST_HEAR, MUST_MUTE = {"human", "inbound"}, {"voicemail", "screener", "ivr"}
    rows = [(r, L.get(r["id"], {}).get("label", "?")) for r in results]
    danger = [(r, l) for r, l in rows if l in MUST_HEAR and r["action"] != "unmute"]
    heard = [(r, l) for r, l in rows if l in MUST_MUTE and r["action"] == "unmute"]
    print("\n=== DANGEROUS: human/inbound left muted or hung up ===")
    for r, l in danger: print(f"  call {r['id']:3d} [{l}] -> {r['action']} ({r['why']})", L[r["id"]].get("note", ""))
    print("  none" if not danger else "")
    print("=== ANNOYING: voicemail/screener/ivr heard ===")
    for r, l in heard: print(f"  call {r['id']:3d} [{l}] -> unmute ({r['why']} @ {r['at']}s)", L[r["id"]].get("note", ""))
    print("\n=== per call ===")
    for r, l in rows:
        dec = next((c for c in r["checks"] if c.get("act") in ("unmute", "hangup")), None)
        lat = f"lat {dec['lat_ms']}ms (stt {dec['stt_ms']} + llm {dec['llm_ms']})" if dec else ""
        print(f"  {r['id']:3d} {l:9s} {r['action']:10s} {r['why']:22s} @{r['at']}s {lat}")
    graded = [(r, l) for r, l in rows if l in MUST_HEAR | MUST_MUTE]
    ok = len(graded) - len(danger) - len(heard)
    print(f"\naccuracy {ok}/{len(graded)} graded calls | dangerous {len(danger)} | annoying {len(heard)}")
    for k in ("final", "partial"):
        cs = [c for r in results for c in r["checks"] if c.get("kind") == k and "lat_ms" in c]
        if cs:
            q = lambda key: (round(statistics.median(c[key] for c in cs)), sorted(c[key] for c in cs)[int(.95 * len(cs))])
            print(f"{k:8s} checks {len(cs):4d}  speech-end->decision p50/p95 {q('lat_ms')} ms | "
                  f"stt {q('stt_ms')} | llm {q('llm_ms')}")
    dec = [c["lat_ms"] for r in results for c in r["checks"] if c.get("act") in ("unmute", "hangup")]
    if dec: print(f"decisive checks {len(dec)}  speech-end->decision p50 {statistics.median(dec):.0f} ms, "
                  f"under 1 s: {sum(d < 1000 for d in dec)}/{len(dec)}")

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--realtime", action="store_true"); ap.add_argument("--calls", help="e.g. 0-20 or 3,7,9")
    ap.add_argument("--model", default="mlx-community/whisper-small-mlx")
    ap.add_argument("--report-only", action="store_true")
    a = ap.parse_args()
    labels = [json.loads(l) for l in open(HERE / "labels.jsonl")]
    out = HERE / "results.jsonl"
    if not a.report_only:
        calls = [json.loads(l) for l in open(HERE / "calls.jsonl")]
        if a.calls:
            ids = {int(x) for x in a.calls.split(",")} if "-" not in a.calls else set(range(*[int(x) + i for i, x in enumerate(a.calls.split("-"))]))
            calls = [c for c in calls if c["id"] in ids]
        audio, t0 = load_shift(); stt, pool = STT(a.model), Pool()
        with open(out, "w") as f:
            for c in calls:
                r = run_call(c, audio, t0, stt, pool, a.realtime); f.write(json.dumps(r, ensure_ascii=False) + "\n"); f.flush()
                print(r["id"], r["action"], r["why"], flush=True)
    report([json.loads(l) for l in open(out)], labels)
