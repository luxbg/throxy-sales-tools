"""Shared driver for the cloud streaming scripts. NOTHING IS SENT unless --send is given (call audio = real people's speech;
needs the user's OK). Streams each clip window (wins dir from the stream prep: <id>.wav 16 kHz s16le + wins.jsonl) in real time,
100 ms chunks, and logs every partial/final with its arrival time (s from utterance start, network included) in the
stream.py schema -> ../out_stream/cloud_<vendor>/results.jsonl, so score_stream.py scores it like the local engines.
Common args: <wins dir> [--send] [--ids file] [--limit N] [--par N]"""
import asyncio, json, os, sys, time, wave
from pathlib import Path

CHUNK_S = 0.1
CANDS = {"en": ["en", "fr"], "nl": ["nl", "en", "fr"], "de": ["de", "en", "fr"], "fr": ["fr", "en"], "sv": ["sv", "en"],
         "da": ["da", "en"], "no": ["no", "en"], "es": ["es", "en"], "it": ["it", "en"], "pt": ["pt", "en"], "pl": ["pl", "en"],
         "fi": ["fi", "sv", "en"], "cs": ["cs", "en"], "ar": ["ar", "en"]}

def arg(k, d): return type(d)(sys.argv[sys.argv.index(k) + 1]) if k in sys.argv else d

class Log:  # collects [t, 0, text] events; text = committed finals + current partial
    def __init__(self, off): self.t0, self.off, self.final, self.partial, self.ev, self.lang = None, off, "", "", [], None
    def start(self): self.t0 = time.perf_counter()
    def update(self, partial=None, final=None):
        if final is not None: self.final, self.partial = (self.final + " " + final).strip(), ""
        if partial is not None: self.partial = partial
        self.ev.append([round(time.perf_counter() - self.t0 - self.off, 3), 0, (self.final + " " + self.partial).strip()])

def chunks(path):
    with wave.open(str(path)) as w: pcm = w.readframes(w.getnframes())
    n = int(16000 * CHUNK_S) * 2
    return [pcm[i:i + n] for i in range(0, len(pcm), n)]

async def paced(log, cks, send):  # real-time pacing against the clock, not sleep-after-send
    log.start()
    for k, c in enumerate(cks):
        await asyncio.sleep(max(0, log.t0 + k * CHUNK_S - time.perf_counter()))
        await send(c)

def main(vendor, key_env, run_clip):
    """run_clip(key, wav_path, cc_lang, log) -> coroutine streaming one clip and filling log."""
    W = Path(sys.argv[1]); rows = [json.loads(l) for l in open(W / "wins.jsonl")]
    if "--ids" in sys.argv: ids = set(open(arg("--ids", "")).read().split()); rows = [r for r in rows if r["id"] in ids]
    rows = rows[:arg("--limit", len(rows))]
    if "--send" not in sys.argv:
        sys.exit(f"{vendor}: would stream {len(rows)} clips ({sum(len(chunks(W / (r['id'] + '.wav'))) for r in rows) * CHUNK_S / 60:.1f} min "
                 f"of real call audio). Not sent: add --send only after the user approved sending call audio to {vendor}.")
    key = os.environ.get(key_env) or sys.exit(f"set {key_env}")
    out = Path(__file__).resolve().parent.parent / "out_stream" / f"cloud_{vendor}"; out.mkdir(parents=True, exist_ok=True)
    sem = asyncio.Semaphore(arg("--par", 4)); res = {}
    async def one(r):
        async with sem:
            log = Log(r["off"])
            try: await run_clip(key, W / f"{r['id']}.wav", r["cc"], log)
            except Exception as e: print(r["id"], "error", repr(e)[:200])
            res[r["id"]] = {"id": r["id"], "text": log.ev[-1][2] if log.ev else "", "lang": log.lang, "events": log.ev or [[0, 0, ""]]}
    async def go(): await asyncio.gather(*map(one, rows))
    asyncio.run(go())
    with open(out / "results.jsonl", "w") as fh:
        for r in rows:
            if r["id"] in res: fh.write(json.dumps(res[r["id"]], ensure_ascii=False) + "\n")
    json.dump({"engine": f"cloud_{vendor}", "chunk_ms": int(CHUNK_S * 1000), "note": "event times include network"}, open(out / "meta.json", "w"))
    print(vendor, len(res), "clips ->", out)
