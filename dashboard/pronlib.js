// Shared by index.html and gen_audio.js: name lookup + the exact text sent to TTS.
(function (W) {
  const nk = t => t.toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/[^a-z0-9 ]/g, "").replace(/\s+/g, " ").trim();
  const PN = {}; for (const k in W.PRON) PN[nk(k)] = W.PRON[k];
  const PLAIN = new Set(W.PRON_PLAIN.map(nk)), SHEET = new Set(W.PRON_SHEET.map(nk));
  function pronOf(name) {
    const n = nk(name); if (n in PN) return { re: PN[n], key: n };
    let best = null; for (const k in PN) if (n.startsWith(k + " ") && (!best || k.length > best.length)) best = k;
    return best ? { re: PN[best], key: best } : null;
  }
  const hasName = name => !!pronOf(name) || PLAIN.has(nk(name));
  // text the TTS reads: the respelling if we have one, else the name as written
  const ttsText = name => { const p = pronOf(name); return p ? p.re.toLowerCase().replace(/-/g, " ") : name; };
  W.PL = { nk, pronOf, hasName, ttsText, SHEET, PLAIN };
})(typeof window !== "undefined" ? window : global.window);
