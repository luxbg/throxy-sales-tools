// usage: node gen_audio.js   (Voice Studio must be running: backend on 127.0.0.1:3900)
// Writes audio/<id>.m4a for every name that has a speaker button, and audio.js (name key -> file).
const fs = require("fs"), path = require("path"), cp = require("child_process");
global.window = {};
require("./pron.js"); require("./pronlib.js"); require("./clients/manifest.js");
const { nk, hasName, ttsText } = window.PL;
const dir = __dirname, out = path.join(dir, "audio"); fs.mkdirSync(out, { recursive: true });
const names = new Map(); // nk -> display name
const add = n => { n = n.trim().replace(/[.,:;]+$/, ""); if (n && !names.has(nk(n))) names.set(nk(n), n); };
for (const [s, n] of window.MANIFEST) {
  add(n);
  global.window = Object.assign(global.window, { CLIENTS: {} }); require("./clients/" + s + ".js");
  const C = window.CLIENTS[s]; add(C.name);
  for (const st of C.steps) if (st.id === "pitch") for (const l of st.lines) for (const m of l.t.matchAll(/\*\*(.+?)\*\*/g)) if (hasName(m[1])) add(m[1]);
  for (const t of C.ref || []) if (t.rows && /proof|rival|compet|vs/i.test(t.label)) for (const r of t.rows) { const k = r[0].split(/ [·(–—:]| \/ |, /)[0]; if (hasName(k)) add(k); }
}
for (const k of Object.keys(window.PRON)) add(k);
for (const k of window.PRON_PLAIN) add(k);
const jobs = [...names].map(([key, name], i) => ({ key, name, text: ttsText(name), file: (key.replace(/ /g, "-") || "x" + i) + ".m4a" }));
// one clip per distinct spoken text
const byText = new Map(); for (const j of jobs) { if (!byText.has(j.text.toLowerCase())) byText.set(j.text.toLowerCase(), j.file); j.file = byText.get(j.text.toLowerCase()); }
(async () => {
  const todo = [...byText].filter(([, f]) => !fs.existsSync(path.join(out, f)));
  console.log(jobs.length, "names,", byText.size, "clips,", todo.length, "to generate");
  let n = 0, fail = [];
  for (const [text, file] of todo) {
    const fd = new FormData();
    fd.set("text", text); fd.set("language", "en"); fd.set("speed", "0.9"); fd.set("seed", "7"); fd.set("instruct", "male, american accent");
    try {
      const r = await fetch("http://127.0.0.1:3900/generate", { method: "POST", body: fd });
      if (!r.ok) throw new Error("HTTP " + r.status);
      const wav = path.join(out, file + ".wav"); fs.writeFileSync(wav, Buffer.from(await r.arrayBuffer()));
      cp.execFileSync("afconvert", ["-f", "m4af", "-d", "aac", "-b", "64000", wav, path.join(out, file)]); fs.unlinkSync(wav);
    } catch (e) { fail.push(text + ": " + e.message); }
    if (++n % 25 === 0) console.log(n + "/" + todo.length);
  }
  const map = {}; for (const j of jobs) if (fs.existsSync(path.join(out, j.file))) map[j.key] = j.file;
  fs.writeFileSync(path.join(dir, "audio.js"), "window.AUDIO=" + JSON.stringify(map) + ";\n");
  console.log("done", Object.keys(map).length, "mapped;", fail.length, "failed", fail.slice(0, 5));
})();
