"""Export each human-labelled call as stereo audio (L = call side, R = your mic), connect-1 s to connect+20 s,
plus an index with both sides' transcripts in that window."""
import json, subprocess
from pathlib import Path
import numpy as np
from replay import load_shift, sec, HERE, STUDY, SR

out = HERE.resolve().parents[1] / "clips_human"; out.mkdir(exist_ok=True)
call, t0 = load_shift("call"); me, t0m = load_shift("me")
labels = {l["id"]: l for l in map(json.loads, open(HERE / "labels.jsonl"))}
calls = [c for c in map(json.loads, open(HERE / "calls.jsonl")) if labels[c["id"]]["label"] == "human"]
tr = [json.loads(l) for l in open(STUDY / "transcripts.jsonl")]
idx = []
for c in calls:
    a = sec(c["connect"]) - 1; b = a + 21
    seg = lambda x, base: np.pad(x[max(0, int((a - base) * SR)): int((b - base) * SR)], (0, 0))
    L, R = seg(call, t0), seg(me, t0m); n = min(len(L), len(R))
    pcm = np.stack([L[:n], R[:n]], 1).astype(np.float32).tobytes()
    f = out / f"call{c['id']:03d}_{c['connect'].replace(':', '')}.m4a"
    subprocess.run(["/opt/homebrew/bin/ffmpeg", "-loglevel", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "2",
                    "-i", "-", "-c:a", "aac", "-b:a", "96k", str(f)], input=pcm, check=True)
    lines = [f"  {r['t']} {'THEM' if r['who'] == 'call' else 'YOU '} {r['text']}" for r in tr if a <= sec(r["t"]) < b]
    replied = any(r["who"] == "me" and a <= sec(r["t"]) < b for r in tr)
    idx.append(f"{f.name}  connect {c['connect']}  you replied: {'yes' if replied else 'no'}\n  note: {labels[c['id']]['note'] or '-'}\n" + "\n".join(lines))
(out / "INDEX.txt").write_text("\n\n".join(idx) + "\n")
print((out / "INDEX.txt").read_text())
