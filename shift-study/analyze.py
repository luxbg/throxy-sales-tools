"""Turns finished screen clips into compact JSONL: one record per distinct screen state.
Runs forever; checks for newly finished clips every 30 s. Stop with: kill $(cat analyze.pid)"""
import datetime, json, os, subprocess, time
from pathlib import Path

ROOT = Path(__file__).parent
CLIPS, FRAMES, OUT = ROOT / "clips", ROOT / "frames", ROOT / "screens.jsonl"
DONE = ROOT / ".done"
EVERY_S = 3          # sample one frame every 3 s
SAME = 0.9           # >= this line overlap with previous screen = same screen, skipped

def overlap(a, b):
    a, b = set(a), set(b)
    return len(a & b) / max(len(a | b), 1)

def process(clip, prev):
    start = datetime.datetime.strptime(clip.stem, "%Y%m%d-%H%M%S")
    tmp = FRAMES / f".{clip.stem}"
    tmp.mkdir(exist_ok=True)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(clip), "-vf", f"fps=1/{EVERY_S},scale=960:-2",
                    "-q:v", "8", str(tmp / "%05d.jpg")], check=True)
    imgs = sorted(tmp.glob("*.jpg"))
    res = subprocess.run([str(ROOT / "ocr")] + [str(p) for p in imgs], capture_output=True, text=True, check=True)
    with OUT.open("a") as out:
        for line in res.stdout.splitlines():
            r = json.loads(line)
            img = Path(r["f"])
            sim = overlap(r["lines"], prev)
            if sim >= SAME:
                img.unlink(); continue
            t = start + datetime.timedelta(seconds=(int(img.stem) - 1) * EVERY_S)
            keep = FRAMES / f"{t:%H%M%S}.jpg"
            img.rename(keep)
            rec = {"t": f"{t:%H:%M:%S}", "img": keep.name}
            if sim < 0.5:
                rec["full"] = r["lines"]          # big change: store whole screen text
            else:                                  # small change: store only the difference
                rec["new"] = [l for l in r["lines"] if l not in set(prev)]
                rec["gone"] = [l for l in prev if l not in set(r["lines"])]
            out.write(json.dumps(rec, ensure_ascii=False) + "\n")
            prev = r["lines"]
    for p in tmp.glob("*.jpg"): p.unlink()
    tmp.rmdir()
    return prev

AUDIO, TRANSCRIPTS = ROOT / "audio", ROOT / "transcripts.jsonl"
MODEL = "mlx-community/whisper-large-v3-turbo"
SR = 16000

def speech_spans(path, dur):
    """(start, end) seconds of non-silent audio, merged across short gaps, capped at 28 s each."""
    log = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path), "-af", "silencedetect=noise=-40dB:d=0.6",
                          "-f", "null", "-"], capture_output=True, text=True).stderr
    spans, pos = [], 0.0
    for line in log.splitlines():
        if "silence_start:" in line:
            s = float(line.split("silence_start:")[1].split()[0])
            if s > pos: spans.append([pos, s])
        elif "silence_end:" in line:
            pos = float(line.split("silence_end:")[1].split("|")[0])
    if dur > pos: spans.append([pos, dur])
    merged = []
    for s, e in spans:
        if merged and s - merged[-1][1] < 1.0 and e - merged[-1][0] <= 28: merged[-1][1] = e
        else: merged.append([s, e])
    return [(s, e) for s, e in merged if e - s >= 0.4]

def transcribe(path):
    import numpy as np, mlx_whisper
    who = path.stem.rsplit("-", 1)[1]
    start = datetime.datetime.strptime(path.stem.rsplit("-", 1)[0], "%Y%m%d-%H%M%S")
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(path), "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    audio = np.frombuffer(raw, np.float32)
    with TRANSCRIPTS.open("a") as out:
        for s, e in speech_spans(path, len(audio) / SR):
            r = mlx_whisper.transcribe(audio[int(s * SR):int(e * SR)], path_or_hf_repo=MODEL,
                                       condition_on_previous_text=False)  # language auto-detected per utterance
            text = r["text"].strip()
            if text:
                t = start + datetime.timedelta(seconds=s)
                out.write(json.dumps({"t": f"{t:%H:%M:%S}", "who": who, "lang": r.get("language"),
                                      "dur": round(e - s, 1), "text": text}, ensure_ascii=False) + "\n")

def main():
    FRAMES.mkdir(exist_ok=True)
    done = set(DONE.read_text().split()) if DONE.exists() else set()
    prev = []
    while True:
        clips = sorted(CLIPS.glob("*.ts"))
        tracks = [sorted(AUDIO.glob(f"*-{w}.caf")) for w in ("call", "me")]
        todo = [(c, process) for c in clips[:-1]] + [(a, transcribe) for t in tracks for a in t[:-1]]
        for path, fn in todo:                 # newest file of each kind is still being recorded
            if path.name in done: continue
            try:
                if fn is process: prev = process(path, prev)
                else: transcribe(path)
            except Exception as e:           # log and move on; never stop the loop
                print(f"{path.name}: {e}", flush=True)
            done.add(path.name)
            with DONE.open("a") as f: f.write(path.name + "\n")
        time.sleep(30)

if __name__ == "__main__":
    main()
