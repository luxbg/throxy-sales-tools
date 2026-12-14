// Data rendering, client switching and search. cockpit.html calls start(draw).
const C = DATA.clients;
const store = {
  get(k, d) { try { return JSON.parse(localStorage.getItem('tt:' + k)) ?? d } catch { return d } },
  set(k, v) { try { localStorage.setItem('tt:' + k, JSON.stringify(v)) } catch {} },
};
const App = { i: 0, draw() {}, goto() {}, key() { return false } };
const byId = new Map(C.map((c, i) => [c.id, i]));
let pins = store.get('pins', []).filter(id => byId.has(id));
const cur = () => C[App.i];
const $ = s => document.querySelector(s);
const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const slots = s => esc(s).replace(/\[[^\]]+\]/g, m => `<mark>${m}</mark>`);
const ICON = { go: '✅ Continue', stop: '❌ Disqualify', flag: '⚠️ Flag', ask: '❓ Ask', split: '↔️ Depends', note: 'ℹ️ Note' };
const NAME_TAG = { yes: 'OK to name', asked: 'Only if asked', anon: 'Never name', unclear: 'Check first' };

function followUp(full) {
  const after = full.split('->').slice(1).join('->').trim();
  return after.replace(/^'(.*?)'(?=\s|$)/, '“$1”');
}
function questionHTML(q, picks = {}) {
  return `<div class="q"><div class="q-head"><span>${esc(q.label)} · ${q.ask === 'must' ? 'must ask' : 'nice to ask'} · ${esc(q.collects)}</span></div>
  <p class="say">${slots(q.guess)}</p>
  <div class="note">Straight version: “${esc(q.original)}”</div>
  <div class="outs">${q.outcomes.map((o, n) => `<button class="out ${o.type} ${picks[q.label] === n ? 'picked' : ''}" data-q="${q.label}" data-o="${n}">
    <b>${ICON[o.type]}</b><span>${esc(o.when)}${['ask', 'split', 'note'].includes(o.type) ? `: ${esc(followUp(o.full))}` : ''}<span class="full">${esc(o.full)}</span></span></button>`).join('')}</div></div>`;
}
const qByLabel = (c, l) => c.qualifying.find(q => q.label === l);

function stepBody(c, step, picks) {
  const swaps = c.swaps.filter(s => s.step === step.id);
  return step.say.map(s => `<p class="say">“${slots(s)}”</p>`).join('')
    + swaps.map(s => `<div class="back" title="${esc(s.titles.join(', '))}"><b class="small">${esc(s.persona)} swap</b> “${slots(s.line)}”</div>`).join('')
    + (step.questions || []).map(l => questionHTML(qByLabel(c, l), picks)).join('')
    + step.notes.map(n => `<div class="note">${slots(n)}</div>`).join('');
}
function stopsHTML(c) {
  return c.stops.concat(c.flags).length ? `<h3>Any time on the call</h3><div class="outs">${c.stops.map(s => `<div class="out stop"><b>${ICON.stop}</b><span>${esc(s)}</span></div>`).join('')}${c.flags.map(s => `<div class="out flag"><b>${ICON.flag}</b><span>${esc(s)}</span></div>`).join('')}</div>` : '';
}

function objectionsHTML(c) {
  const dnc = c.objections.filter(o => o.dnc);
  const list = [...dnc, ...c.rules.map(r => ({ ...r, rule: true })), ...c.objections.filter(o => !o.dnc)];
  return `<input type="search" id="objq" placeholder="Filter objections" aria-label="Filter objections">
  ${c.coach.map(t => `<div class="note">${esc(t)}</div>`).join('')}
  <div id="objlist">${list.map(o => `<details class="obj ${o.dnc ? 'dnc' : ''} ${o.rule ? 'rule' : ''}" data-text="${esc([o.trigger, ...o.also].join(' ').toLowerCase())}">
    <summary>${esc(o.trigger)}</summary><div>
    ${o.also.length ? `<div class="note">${esc(o.also.join(' '))}</div>` : ''}
    ${o.dnc ? '<div class="note"><b>Word for word. End the call. Mark Do Not Contact.</b></div>' : ''}
    <p class="say">“${slots(o.answer)}”</p>
    ${o.back ? `<div class="back">“${slots(o.back)}”</div>` : ''}
    ${o.notes.map(n => `<div class="note">${esc(n)}</div>`).join('')}
    </div></details>`).join('')}${c.competitors.map(r => `<details class="obj" data-text="${esc(('rival ' + r.mention).toLowerCase())}">
    <summary>Rival: ${esc(r.mention)}</summary><div>${r.reply.map(t => `<p class="say">“${slots(t)}”</p>`).join('')}</div></details>`).join('')}</div>
    ${c.objectionNotes.map(t => `<div class="note">${esc(t)}</div>`).join('')}`;
}
function proofHTML(c) {
  return (c.proof.length || c.refNotes.length ? '' : '<p class="note">This track has no client references. Name no customer.</p>') + c.refNotes.map(t => `<p>${esc(t)}</p>`).join('') + c.proof.map(p => `<div class="ref"><b>${esc(p.who)}</b> <span class="tag ${p.name}">${NAME_TAG[p.name]}</span>
    <div class="small">${esc(p.scale)} · ${esc(p.result)}</div><div class="note">${esc(p.rule)}</div></div>`).join('');
}
function jargonHTML(c) {
  if (!c.jargon.length) return '<p class="note">This track has no jargon table.</p>';
  return `<input type="search" id="jargq" placeholder="Search jargon" aria-label="Search jargon">` + c.jargon.map(j =>
    `<div class="jarg"><b>${esc(j.term)}</b> <span class="dim small">${j.group === 'Reference' ? 'reference' : ''}</span><div>${esc(j.means)}</div><div class="do">→ ${esc(j.do)}</div></div>`).join('');
}
function cheatHTML(c) {
  return `<h3>Name</h3><div>${c.say ? 'Say ' + esc(c.say) : 'No pronunciation in the track.'}</div>`
    + c.cheat.map(s => `<h3>${esc(s.title)}</h3>${s.lines.map(l => `<p style="margin:4px 0">${esc(l)}</p>`).join('')}`).join('')
    + `<h3>Persona job titles</h3>${Object.entries(c.personaTitles).map(([k, v]) => `<p class="small"><b>${esc(k)}:</b> ${esc(v.join(', '))}</p>`).join('') || '<p class="small">One pitch, no personas.</p>'}`
    + `<h3>Original lines from the export</h3>${[...c.original.pitch, ...c.original.close, ...c.objections.flatMap(o => o.original.map(t => `${o.trigger}: ${t}`))].map(t => `<p class="small dim" style="margin:3px 0">${esc(t)}</p>`).join('')}`;
}
function cardHTML(c) {
  const k = c.quickCard, cell = (t, v) => `<div><h4>${t}</h4>${v}</div>`, list = a => `<ul>${a.map(x => `<li>${esc(x)}</li>`).join('')}</ul>`;
  return `<h2>New client? Read this first: ${esc(c.name)}</h2><p class="say">${esc(k.sells)}</p><div class="card-grid">
  ${cell('Who pays and why', esc(k.money))}${cell("Who you're calling", esc(k.calling))}${cell('Their bad week', esc(k.badWeek))}
  ${cell('The pain to hunt', `<b>${esc(k.pain)}</b>`)}${cell('Best proof', esc(k.proof))}${cell('The meeting', esc(k.meeting))}
  ${cell('Fastest disqualifiers', list(k.disqualifiers))}${cell('Words to know', `<ul>${k.jargon.map(([t, m]) => `<li><b>${esc(t)}</b>: ${esc(m)}</li>`).join('')}</ul>`)}
  ${cell(c.say ? `Say it ${esc(c.say)}. Don't confuse` : "Don't confuse", list(k.confuse))}</div>
  <p style="margin:16px 0 0"><button class="on" data-close>Got it, show the script</button></p>`;
}

const REF_TABS = [['obj', 'Objections', objectionsHTML], ['proof', 'Proof', proofHTML], ['jarg', 'Jargon', jargonHTML], ['cheat', 'Cheat sheet', cheatHTML]];

function openDialog(html) { const d = $('#dlg'); d.innerHTML = html; if (!d.open) d.showModal(); d.scrollTop = 0; }
function showCard() { openDialog(cardHTML(cur())); store.set('seen:' + cur().id, 1); }
const norm = s => String(s).normalize('NFD').replace(/\p{M}/gu, '').toLowerCase().replace(/[^a-z0-9]/g, '');
function setClient(i, quiet) {
  App.i = (i + C.length) % C.length;
  const c = cur();
  store.set('client', c.id);
  store.set('variant:' + c.group, c.id);
  store.set('recent', [c.id, ...store.get('recent', []).filter(id => id !== c.id)].slice(0, 8));
  if ($('#dlg').open) $('#dlg').close();
  App.draw();
  if (!quiet && !store.get('seen:' + c.id)) showCard();
}

// Name from a dialer ("Conveo Retail", "draftaid", "Johnson Controls") -> client index, or -1 if unsure.
function resolveClient(text) {
  const q = norm(text);
  if (!q) return -1;
  const exact = C.findIndex(c => norm(c.id) === q || norm(c.name) === q);
  if (exact >= 0) return exact;
  let m = C.filter(c => norm(c.group) === q || norm(c.company) === q);
  if (!m.length && q.length >= 4) m = C.filter(c => norm(c.name).includes(q) || q.includes(norm(c.name)));
  if (!m.length || new Set(m.map(c => c.group)).size > 1) return -1;
  const last = store.get('variant:' + m[0].group);
  return byId.get(m.some(c => c.id === last) ? last : m[0].id);
}
// Hook for the dialer extension: window.openClient(name), a {type:'tt:client', client} message, or index.html#name.
window.openClient = text => { const i = resolveClient(text); if (i >= 0 && i !== App.i) setClient(i); return i >= 0; };
addEventListener('message', e => { if (e.data?.type === 'tt:client') window.openClient(e.data.client); });
const fromHash = () => window.openClient(decodeURIComponent(location.hash.slice(1)));
addEventListener('hashchange', fromHash);

const chip = id => { const c = C[byId.get(id)]; return `<button data-client="${byId.get(id)}" class="${byId.get(id) === App.i ? 'on' : ''}">${esc(c.name)}</button>`; };
function clientBar() {
  const c = cur(), ids = pins.length ? pins : store.get('recent', []).filter(id => byId.has(id));
  const variants = C.filter(x => x.group === c.group);
  return `<button data-picker class="pick">All clients (K)</button><span class="small dim">${pins.length ? 'Today' : 'Recent'}</span>
    ${(ids.includes(c.id) ? ids : [c.id, ...ids]).map(chip).join('')}
    ${variants.length > 1 ? `<span class="variants"><span class="small dim">${esc(c.group)}:</span>${variants.map(v => `<button data-client="${byId.get(v.id)}" aria-pressed="${v.id === c.id}">${esc(v.variant)}</button>`).join('')}</span>` : ''}`;
}

function pickerList(v) {
  const words = v.toLowerCase().split(/\s+/).filter(Boolean).map(norm);
  const list = C.filter(c => { const t = norm([c.group, c.name, c.variant, c.company, c.id].join(' ')); return words.every(w => t.includes(w)); })
    .sort((a, b) => norm(b.name).startsWith(norm(v)) - norm(a.name).startsWith(norm(v)));
  $('#pl').innerHTML = list.map(c => `<div class="row"><label title="Add to today's clients"><input type="checkbox" data-pin="${c.id}" ${pins.includes(c.id) ? 'checked' : ''}><span class="sr">Add ${esc(c.name)} to today</span></label>
    <button data-client="${byId.get(c.id)}"><b>${esc(c.name)}</b><span class="small dim">${esc(c.oneLiner)}</span></button></div>`).join('') || '<p class="note">No client matches.</p>';
}
function openPicker() {
  openDialog(`<input type="search" id="pq" placeholder="Type a client name, then Enter" aria-label="Find a client">
    <p class="note">Tick the clients you're calling today and they stay in the top bar. C cycles through them.
    <span id="pc"></span> <button data-unpin>Untick all</button></p><div id="pl"></div>`);
  pickerList(''); pinCount(); $('#pq').focus();
}
const pinCount = () => { $('#pc').textContent = `${pins.length} ticked.`; };
function nextClient() {
  const ids = pins.length ? pins : store.get('recent', []).filter(id => byId.has(id));
  if (ids.length) setClient(byId.get(ids[(ids.indexOf(cur().id) + 1) % ids.length]));
}

function searchIndex() {
  return C.flatMap((c, i) => [
    ...c.flow.map((s, n) => ({ i, sec: 'flow', step: n, label: s.title, text: [...s.say, ...s.notes].join(' ') })),
    ...c.qualifying.map(q => ({ i, sec: 'flow', step: Math.max(0, c.flow.findIndex(s => (s.questions || []).includes(q.label))), label: q.label + ' ' + q.collects, text: [q.guess, q.original, ...q.outcomes.map(o => o.when + ' ' + o.full)].join(' ') })),
    ...[...c.rules, ...c.objections].map(o => ({ i, sec: 'obj', label: o.trigger, text: [...o.also, o.answer, o.back].join(' ') })),
    ...c.competitors.map(r => ({ i, sec: 'obj', label: r.mention, text: r.reply.join(' ') })),
    ...c.proof.map(p => ({ i, sec: 'proof', label: p.who, text: p.scale + ' ' + p.result })),
    ...c.jargon.map(j => ({ i, sec: 'jarg', label: j.term, text: j.means + ' ' + j.do })),
    ...c.cheat.map(s => ({ i, sec: 'cheat', label: s.title, text: s.lines.join(' ') })),
  ]);
}
let INDEX;
let hits = [];
function openSearch() {
  INDEX ??= searchIndex();
  openDialog(`<input type="search" id="gq" placeholder="Search all clients: CATIA, cost, structure chart…" aria-label="Search all clients"><div id="gr"><p class="note">Enter opens the first result.</p></div>`);
  $('#gq').focus();
}
function jump(h) {
  $('#dlg').close();
  if (h.i !== App.i) setClient(h.i, true);
  App.goto(h.sec, h.step);
  if (h.sec !== 'flow') requestAnimationFrame(() => {
    const el = [...document.querySelectorAll('details.obj summary,.jarg b,.ref b,#ref h3')].find(e => e.textContent.replace(/^Rival: /, '') === h.label);
    if (!el) return;
    if (el.parentElement.tagName === 'DETAILS') el.parentElement.open = true;
    el.scrollIntoView({ block: 'center' });
  });
}

document.addEventListener('input', e => {
  const v = e.target.value.toLowerCase().trim();
  if (e.target.id === 'objq') document.querySelectorAll('#objlist details').forEach(d => { d.hidden = !d.dataset.text.includes(v); });
  if (e.target.id === 'jargq') document.querySelectorAll('.jarg').forEach(d => { d.hidden = !d.textContent.toLowerCase().includes(v); });
  if (e.target.id === 'pq') pickerList(v);
  if (e.target.id === 'gq') {
    const words = v.split(/\s+/);
    hits = v ? INDEX.filter(h => words.every(w => (C[h.i].name + ' ' + h.label + ' ' + h.text).toLowerCase().includes(w))).sort((a, b) => (b.i === App.i) - (a.i === App.i)).slice(0, 25) : [];
    $('#gr').innerHTML = hits.map((h, n) => `<button class="hit" data-hit="${n}"><b>${esc(C[h.i].name)} · ${esc(h.label)}</b><div class="small dim">${esc(h.text.slice(0, 130))}</div></button>`).join('') || '<p class="note">No match. Try one word.</p>';
  }
});
document.addEventListener('click', e => {
  const t = e.target.closest('[data-client],[data-card],[data-search],[data-picker],[data-unpin],[data-close],[data-hit],.out[data-q]');
  if (!t) return;
  if (t.dataset.client) setClient(+t.dataset.client);
  else if ('card' in t.dataset) showCard();
  else if ('search' in t.dataset) openSearch();
  else if ('picker' in t.dataset) openPicker();
  else if ('unpin' in t.dataset) { pins = []; store.set('pins', pins); pickerList($('#pq').value); pinCount(); App.draw(); }
  else if ('close' in t.dataset) $('#dlg').close();
  else if (t.dataset.hit) jump(hits[+t.dataset.hit]);
  else { t.classList.toggle('open'); App.pick?.(t.dataset.q, +t.dataset.o); }
});
document.addEventListener('change', e => {
  const id = e.target.dataset.pin;
  if (!id) return;
  pins = e.target.checked ? [...pins, id] : pins.filter(x => x !== id);
  store.set('pins', pins); pinCount(); App.draw();
});
document.addEventListener('keydown', e => {
  if (e.target.matches('input:not([type=checkbox])')) {
    if (e.target.id === 'pq' && e.key === 'Enter') $('#pl button')?.click();
    if (e.target.id === 'gq' && e.key === 'Enter' && hits[0]) jump(hits[0]);
    if (e.key === 'Escape') e.target.blur();
    return;
  }
  if ($('#dlg').open || e.metaKey || e.ctrlKey || e.altKey) return;
  if (e.key === ' ' && e.target.matches('button,summary')) return;
  if (e.key === '/') { e.preventDefault(); openSearch(); }
  else if (e.key === '?') showCard();
  else if (e.key === 'k') { e.preventDefault(); openPicker(); }
  else if (e.key === 'c') nextClient();
  else if (App.key(e)) e.preventDefault();
});

function start(draw) {
  App.draw = draw;
  document.body.insertAdjacentHTML('beforeend', '<dialog id="dlg" aria-label="Details"></dialog>');
  const wanted = resolveClient(decodeURIComponent(location.hash.slice(1)));
  setClient(wanted >= 0 ? wanted : byId.get(store.get('client')) ?? byId.get('draftaid') ?? 0);
}
