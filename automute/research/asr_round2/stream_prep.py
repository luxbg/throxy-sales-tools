"""Write the streaming clip windows (speech clips: call audio from 0.3 s before to 0.7 s after; noise clips: exact span) as <dir>/<id>.wav
+ <dir>/wins.jsonl {id, off (s from window start to utterance start), cc}. Used by stream_swift, kyutai_stream.py, cloud/*.
Usage: python3 stream_prep.py <dir>"""
import json, sys
from pathlib import Path
from clips import A, SR, load_clips, read, write

W = Path(sys.argv[1]); W.mkdir(parents=True, exist_ok=True); calls = {}
with open(W / "wins.jsonl", "w") as fh:
    for c in load_clips():
        if c["kind"] not in ("speech", "noise"): continue
        pcm = calls.get(c["file"])
        if pcm is None: calls = {c["file"]: (pcm := read(A.parent / "live_calls" / c["file"]))}
        pre, post = (0.3, 0.7) if c["kind"] == "speech" else (0, 0)  # noise clips sit between utterances: no padding
        s0 = max(0, int((c["start"] - pre) * SR)); write(W / f"{c['id']}.wav", pcm[s0:min(len(pcm), int((c["end"] + post) * SR))])
        fh.write(json.dumps({"id": c["id"], "off": round(c["start"] - s0 / SR, 4), "cc": c["cc_lang"]}) + "\n")
