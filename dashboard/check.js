// usage: node check.js <slug> [<slug>...]   (no args = all except draftaid)
const fs = require("fs"), path = require("path");
const dir = __dirname;
const slugs = process.argv.slice(2).length ? process.argv.slice(2)
  : fs.readdirSync(path.join(dir, "clients")).filter(f => f.endsWith(".js") && f !== "manifest.js").map(f => f.slice(0, -3));
let bad = 0;
for (const slug of slugs) {
  const err = [];
  try {
    global.window = {}; delete require.cache[require.resolve(path.join(dir, "clients", slug + ".js"))];
    require(path.join(dir, "clients", slug + ".js"));
    const C = window.CLIENTS[slug]; if (!C) throw new Error("window.CLIENTS['" + slug + "'] missing");
    const src = fs.readFileSync(path.join(dir, "src", slug + ".json"), "utf8");
    const srcJson = JSON.parse(src);
    const L = (a) => a.reduce((n, x) => n + x.length, 0);
    if (C.slug !== slug) err.push("slug field mismatch");
    if (!C.name) err.push("name missing");
    const ids = C.steps.map(s => s.id);
    if (new Set(ids).size !== ids.length) err.push("duplicate step ids");
    if (ids[0] !== "open" || ids[1] !== "pitch" || ids[ids.length - 1] !== "wrap") err.push("steps must start open,pitch and end wrap");
    const bookAt = ids.indexOf("book"); if (bookAt < 0) err.push("book step missing");
    const phasesOk = ["open", "pitch", "fit", "book", "lock", "wrap"];
    C.steps.forEach((s, i) => {
      if (!phasesOk.includes(s.phase)) err.push(s.id + ": bad phase");
      if (s.q) {
        if (!s.label || !s.say || typeof s.must !== "boolean") err.push(s.id + ": q needs label, say, must");
        if (s.must && !(i < bookAt)) err.push(s.id + ": must question after book");
        if (!s.must && !(i > bookAt)) err.push(s.id + ": nice question before book");
        const n = L([s.say, ...(s.ok || []), ...(s.dq || []), ...(s.maybe || []), ...(s.unclear || []).map(u => u.when + u.say), s.note || ""]);
        if (n > 1300) err.push(s.id + ": question text " + n + " > 1300");
      } else {
        if (!Array.isArray(s.lines) || !s.lines.length) err.push(s.id + ": lines missing");
        for (const l of s.lines || []) if (!["say", "ask", "cue", "wait"].includes(l.k) || !l.t) err.push(s.id + ": bad line");
        const n = L((s.lines || []).map(l => l.t)) + (s.guard || "").length;
        const cap = s.id === "pitch" ? 1100 : 900;
        if (n > cap) err.push(s.id + ": text " + n + " > " + cap);
      }
    });
    const srcQs = srcJson.sections.filter(x => x.title === "Qualifying Questions").flatMap(x => x.blocks).filter(b => b.kind === "question");
    const outQs = C.steps.filter(s => s.q);
    if (outQs.length !== srcQs.length) err.push("question count " + outQs.length + " != sheet " + srcQs.length);
    for (const q of srcQs) if (!outQs.some(o => o.label === q.label)) err.push("missing question " + q.label);
    if (C.objections.length > 10) err.push("more than 10 objections");
    const srcObjRows = srcJson.sections.filter(x => x.title === "Objection Responses").flatMap(x => x.blocks).filter(b => b.kind === "table").flatMap(b => b.rows).length;
    if (C.objections.length + (C.dnc ? 1 : 0) < Math.min(srcObjRows, 10) ) err.push("objections dropped: " + (C.objections.length + (C.dnc ? 1 : 0)) + " vs sheet " + srcObjRows);
    const ids2 = C.objections.map(o => o.id); if (new Set(ids2).size !== ids2.length) err.push("duplicate objection ids");
    for (const o of C.objections) {
      if (!o.label || !Array.isArray(o.say) || !o.say.length) err.push((o.id || "?") + ": objection needs label, say[]");
      const n = L([...(o.say || []), o.ask || "", o.note || "", o.back || ""]);
      if (n > 650) err.push(o.id + ": objection text " + n + " > 650");
    }
    if (C.dnc) {
      if (!C.dnc.script) err.push("dnc script missing");
      else {
        const flat = s => s.replace(/[\s'"‘’“”]/g, "").toLowerCase();
        if (!flat(src).includes(flat(C.dnc.script).slice(0, 80))) err.push("dnc script not verbatim from sheet");
      }
    }
    if (!Array.isArray(C.ref)) err.push("ref must be an array of tabs");
    else for (const t of C.ref) if (!t.label || !(t.rows || t.list)) err.push("bad ref tab " + t.label);
    // facts: numbers in pitch + objection text must exist in the sheet
    const srcNums = new Set((src.match(/\d[\d,.]*\d|\d/g) || []).map(x => x.replace(/[,.]$/, "")));
    const txt = [...C.steps.filter(s => !s.q).flatMap(s => (s.lines || []).map(l => l.t)),
      ...C.objections.flatMap(o => [...o.say, o.ask || "", o.note || ""])].join(" ");
    for (const m of new Set(txt.match(/\d[\d,.]*\d|\d/g) || [])) {
      const k = m.replace(/[,.]$/, "");
      if (!srcNums.has(k) && !["30", "1", "2", "3", "45"].includes(k) && !(k in {})) err.push("number not in sheet: " + k);
    }
    const stray = (JSON.stringify(C).match(/\{\{[^}]*\}\}|\[(?!Day\]|Time\])[A-Za-z ]+\]/g) || []).filter(p => !src.includes(p)); // fill-ins written on the sheet itself are fine
    if (stray.length) err.push("stray placeholders: " + [...new Set(stray)].join(", "));
  } catch (e) { err.push("load error: " + e.message); }
  if (err.length) { bad++; console.log("FAIL " + slug + "\n  - " + err.join("\n  - ")); } else console.log("OK " + slug);
}
process.exit(bad ? 1 : 0);
