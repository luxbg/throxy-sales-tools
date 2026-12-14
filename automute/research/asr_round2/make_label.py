"""Write label.html: low/med-confidence reference clips (humans first) with embedded mp3 (exact clip + ±1 s context),
model guess pre-filled, Save -> reference_user.json download. Usage: python3 make_label.py"""
import base64, json, subprocess, html
from clips import A, SR, ROOT, load_clips, read

def mp3(pcm):  # int16 mono 16 kHz -> mp3 bytes via ffmpeg
    return subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "s16le", "-ar", str(SR), "-ac", "1", "-i", "-", "-b:a", "48k", "-f", "mp3", "-"],
                          input=pcm.tobytes(), capture_output=True, check=True).stdout

clips = {c["id"]: c for c in load_clips()}
ref = [json.loads(l) for l in open(ROOT / "reference.jsonl")]
pick = sorted((r for r in ref if r["conf"] != "high"), key=lambda r: (clips[r["id"]]["label"] != "human", r["conf"] != "low"))[:40]
rows = []
for r in pick:
    c = clips[r["id"]]; pcm = read(A.parent / "live_calls" / c["file"])
    s, e = int(c["start"] * SR), int(c["end"] * SR)
    src = lambda a, b: "data:audio/mpeg;base64," + base64.b64encode(mp3(pcm[max(0, a):min(len(pcm), b)])).decode()
    rows.append(f"""<tr><td><b>{r['id']}</b><br><small>{c['label']}{'/' + c['sub'] if c['sub'] else ''}<br>phone: {c['cc_lang'] or '?'} · guess lang: {r['lang']}<br>{e / SR - s / SR:.1f} s · {r['conf']}</small></td>
<td><small>clip</small><br><audio controls preload="none" src="{src(s, e)}"></audio><br><small>±1 s context</small><br><audio controls preload="none" src="{src(s - SR, e + SR)}"></audio></td>
<td><input data-id="{r['id']}" value="{html.escape(r['text'])}" aria-label="transcript for {r['id']}"></td></tr>""")

page = f"""<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Reference labels</title>
<style>
:root{{--bg:#fff;--fg:#1a1a1a;--line:#ddd;--muted:#666;--accent:#2563eb}}
@media (prefers-color-scheme:dark){{:root{{--bg:#161616;--fg:#eee;--line:#333;--muted:#aaa;--accent:#60a5fa}}}}
body{{background:var(--bg);color:var(--fg);font:15px/1.4 system-ui,sans-serif;margin:0 16px 80px}}
table{{border-collapse:collapse;width:100%}} td{{border-bottom:1px solid var(--line);padding:10px 8px;vertical-align:top}}
small{{color:var(--muted)}} audio{{width:240px;max-width:100%}}
input{{width:100%;box-sizing:border-box;font:inherit;padding:6px;background:var(--bg);color:var(--fg);border:1px solid var(--line);border-radius:4px}}
input.edited{{border-color:var(--accent)}}
#bar{{position:sticky;top:0;background:var(--bg);padding:12px 0;border-bottom:1px solid var(--line);display:flex;gap:12px;align-items:center}}
button{{font:inherit;padding:8px 16px;background:var(--accent);color:#fff;border:0;border-radius:4px;cursor:pointer}}
</style>
<div id="bar"><button id="save">Save reference_user.json</button><small>{len(rows)} clips. Type what you hear in the clip itself (not the context). Leave empty if unintelligible. Edited boxes turn blue.</small></div>
<table>{''.join(rows)}</table>
<script>
document.querySelectorAll('input').forEach(i => {{ const v0 = i.value; i.addEventListener('input', () => i.classList.toggle('edited', i.value !== v0)); }});
document.getElementById('save').onclick = () => {{
  const out = {{}}; document.querySelectorAll('input[data-id]').forEach(i => out[i.dataset.id] = i.value.trim());
  const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([JSON.stringify(out, null, 1)], {{type: 'application/json'}}));
  a.download = 'reference_user.json'; a.click();
}};
</script>"""
open(ROOT / "label.html", "w").write(page)
print(len(rows), "clips ->", ROOT / "label.html")
