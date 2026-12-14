"""Cut player clips (call side + your mic, separate mp3s) and decision timelines for demo/ from results.jsonl."""
import json, shutil, subprocess
from pathlib import Path
import numpy as np
from replay import load_shift, sec, SR, HERE

PICKS = {  # id: (group, title)
    1: ("people", "Real person, German"), 3: ("people", "Real person, quick hello"), 7: ("people", "Real person, says her name"),
    32: ("people", "Real person"), 124: ("people", "Real person, double hello"), 128: ("people", "Real person, wrong number"),
    134: ("people", "Real person, unmuted by silence rule"),
    51: ("inbound", "Inbound callback"), 60: ("inbound", "Inbound callback"),
    16: ("caught", "French voicemail"), 45: ("caught", "Google call screener"), 65: ("caught", "Personal voicemail"),
    88: ("caught", "Phone menu"), 91: ("caught", "Gemini call screener"), 55: ("caught", "German carrier message"),
    34: ("heard", "Number not in service: silence rule"), 62: ("heard", "Orange voicemail: unsure"),
    46: ("heard", "German carrier: called human"), 94: ("heard", "Personal voicemail: silence rule"),
}
CHIME = 0.6  # the end-call sound before connect / at the end

def main():
    out = HERE.resolve().parents[1] / "demo"; (out / "audio").exists() and shutil.rmtree(out / "audio"); (out / "audio").mkdir(parents=True)
    call, t0 = load_shift("call"); me, t0m = load_shift("me")
    L = {l["id"]: l for l in map(json.loads, open(HERE / "labels.jsonl"))}
    C = {c["id"]: c for c in map(json.loads, open(HERE / "calls.jsonl"))}
    R = {r["id"]: r for r in map(json.loads, open(HERE / "results.jsonl"))}
    data = []
    for cid, (group, title) in PICKS.items():
        c, r = C[cid], R[cid]
        conn, end = sec(c["connect"]) - t0, sec(c["end"]) - t0
        a = conn - CHIME; b = min(end + CHIME, conn + 25)
        files = {}
        for name, src, base in (("call", call, t0), ("me", me, t0m)):
            clip = src[int((a + t0 - base) * SR): int((b + t0 - base) * SR)].astype(np.float32)
            f = f"audio/{cid:03d}-{name}.mp3"
            subprocess.run(["/opt/homebrew/bin/ffmpeg", "-loglevel", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-",
                            "-c:a", "libmp3lame", "-b:a", "48k", str(out / f)], input=clip.tobytes(), check=True)
            files[name] = f
        checks = []
        for k in r["checks"]:
            if k.get("filtered"): checks.append({"t": round(k["t"] + CHIME, 2), "text": k["raw"], "label": "filtered", "kind": k["kind"]})
            else: checks.append({"t": round(k["t"] + CHIME + (k["stt_ms"] + k["llm_ms"]) / 1000, 2), "text": k["text"],
                                 "label": k["label"], "conf": k["conf"], "kind": k["kind"], "act": k["act"]})
        data.append({"id": cid, "group": group, "title": title, "label": L[cid]["label"], "dur": round(b - a, 2), "connect": CHIME,
                     "callEnd": round(end - a, 2), "action": r["action"], "why": r["why"],
                     "at": None if r["at"] is None else round(r["at"] + CHIME, 2), "inbound": c["inbound"], **files, "checks": checks})
    json.dump(data, open(out / "data.json", "w"), ensure_ascii=False)
    print(len(data), "clips")

if __name__ == "__main__":
    main()
