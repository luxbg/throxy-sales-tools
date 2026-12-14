"""Step 4: listening page. For picked calls: original audio + "what you'd hear" (silent while muted, chime at unmute,
cut at re-mute/hang-up), with the Jev timeline. Writes examples.html (audio embedded)."""
import base64, html, json, subprocess, sys
from pathlib import Path
import numpy as np
HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
from sim import load, V, SR

R = {r["file"]: r for r in map(json.loads, open(HERE / "events.jsonl"))}
first = lambda r: r["events"][0] if r["events"] else (None, "muted", "")

def chime():
    t = np.arange(int(0.25 * SR)) / SR
    return np.concatenate([0.2 * np.sin(2 * np.pi * f * t[: len(t) // 2]) for f in (880, 1320)]).astype(np.float32)

def heard(r):
    a = load(r["file"]); out = np.zeros_like(a); off = SR  # file index of t=0
    ev = r["events"]
    if ev and ev[0][1] == "unmute":
        s = off + int(ev[0][0] * SR); e = off + int(ev[1][0] * SR) if len(ev) > 1 else len(a)
        out[s:e] = a[s:e]; c = chime()[: max(0, len(a) - s)]; out[s:s + len(c)] += c
    end = next((off + int(t * SR) for t, act, _ in ev if "hangup" in act), len(a))
    return out[: min(len(a), end + SR // 4)]

def mp3(x):
    pcm = (np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes()
    b = subprocess.run(["/opt/homebrew/bin/ffmpeg", "-loglevel", "error", "-f", "s16le", "-ar", str(SR), "-ac", "1", "-i", "-",
                        "-b:a", "48k", "-f", "mp3", "-"], input=pcm, capture_output=True, check=True).stdout
    return "data:audio/mpeg;base64," + base64.b64encode(b).decode()

def card(f, note):
    r = R[f]; s = V.get(f, {})
    evs = " → ".join(f"<b>{a}</b> at {t:.2f} s <small>({html.escape(w)})</small>" for t, a, w in r["events"]) or "<b>stays muted</b> until call end"
    rows = "".join(f"<tr><td>{n} s</td><td>{n - 1 + (s[n]['ms'] + s[n]['jev_ms']) / 1000:.2f} s</td><td>{html.escape(s[n]['text']) or '<i>(nothing)</i>'}</td>"
                   f"<td>{s[n]['probs']['human']:.2f}</td><td>{sum(s[n]['probs'].get(k, 0) for k in ('voicemail', 'call_screener', 'phone_menu')):.2f}</td></tr>"
                   for n in sorted(s) if n <= 10)
    name = f[16:].split("_")[0].replace("-", " ")
    return (f'<section><h2>{html.escape(name)} <span class="tag {r["label"]}">{r["label"]}{" / " + r["sub"] if r["sub"] else ""}</span></h2>'
            f'<p class="note">{note}</p><p>{evs}</p>'
            f'<div class="pl"><label>Original (starts 1 s before connect)</label><audio controls src="{mp3(load(f))}"></audio></div>'
            f'<div class="pl"><label>What you would hear</label><audio controls src="{mp3(heard(r))}"></audio></div>'
            f'<details><summary>Qwen3 + Jev timeline</summary><table><tr><th>audio 0→</th><th>verdict at</th><th>Qwen3 heard</th><th>P(human)</th><th>P(machine)</th></tr>{rows}</table></details></section>')

def pick():
    hum = sorted((r for r in R.values() if r["label"] == "human" and first(r)[1] == "unmute"), key=lambda r: first(r)[0])
    mac = [r for r in R.values() if r["label"] == "machine" and r["sub"] != "silence"]
    out = [(r["file"], "Human: fastest unmutes") for r in hum[:3]]
    out += [(r["file"], "Human: median") for r in hum[len(hum) // 2: len(hum) // 2 + 2]]
    out += [(r["file"], "Human: slowest") for r in hum[-3:]]
    out += [(r["file"], "Human: never unmuted (miss)") for r in R.values() if r["label"] == "human" and first(r)[1] != "unmute"]
    out += [(r["file"], "Human: HUNG UP (dangerous)") for r in R.values() if r["label"] == "human" and any("hangup" in e[1] for e in r["events"])]
    out += [(r["file"], "Machine: let through, then re-muted + hung up") for r in mac if first(r)[1] == "unmute" and len(r["events"]) > 1][:5]
    out += [(r["file"], "Machine: let through, never re-muted (leak)") for r in mac if first(r)[1] == "unmute" and len(r["events"]) == 1][:5]
    out += [(r["file"], "Machine: hung up while still muted") for r in mac if first(r)[1] == "hangup"][:4]
    return out

if __name__ == "__main__":
    cards = "".join(card(f, n) for f, n in pick())
    css = """body{font:14px -apple-system,sans-serif;max-width:900px;margin:24px auto;padding:0 16px;background:#fafafa;color:#222}
section{background:#fff;border:1px solid #ddd;border-radius:10px;padding:14px;margin:14px 0}h2{font-size:16px;margin:0}
.tag{font-size:12px;padding:2px 8px;border-radius:10px;margin-left:6px}.human{background:#bbf7d0}.machine{background:#fecaca}
.note{color:#666;margin:4px 0}.pl{display:flex;align-items:center;gap:10px;margin:4px 0}.pl label{width:190px;font-size:12px;color:#555}
audio{flex:1}table{width:100%;border-collapse:collapse;margin-top:6px}td,th{padding:3px 6px;border-bottom:1px solid #eee;text-align:left;font-size:13px}"""
    (HERE / "examples.html").write_text(f'<!doctype html><meta charset="utf-8"><title>Automute replay</title><style>{css}</style>'
        f'<h1>Automute replay: timing unmute + Qwen3 + Jev v8</h1><p>Times are from "Call connected". The rule unmutes on a short greeting followed by a 0.8 s pause '
        f'(or silence), and Jev hangs up at P(machine) ≥ 0.7, re-muting first if the call was already live. In "What you would hear", muted parts are silent, the chime marks the unmute, and the audio stops at a re-mute or hang-up.</p>{cards}')
    print("ok", len(pick()))
