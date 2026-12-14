// Dialer page: reads call status from the DOM, shows the top panel, clicks End call (only if real hang-up is on).
const $ = (s) => document.querySelector(s);
let enabled = true, hangup = false, mute = false, lastBeat = 0, beat = {}, state = 'muted', why = '', down = false, wouldHang = false;
let lines = [], dom = {}, sentAt = 0, cid = 0, err = '', lastOrigin = '';

// ---------- panel (shadow DOM so the page's styles can't leak in) ----------
// A small state badge that can be dragged anywhere; reason, transcript and switches open on hover, keyboard focus or a click on the state.
const host = document.createElement('div');
host.style.cssText = 'position:fixed;left:0;top:0;z-index:2147483647';
const root = host.attachShadow({mode: 'open'});
root.innerHTML = `<style>
  .p{--c:#8b8f99;--bg:rgba(22,23,27,.94);font:12px/1.35 -apple-system,system-ui,sans-serif;color:#eef0f4;position:relative;box-sizing:border-box;
     width:max-content;padding:4px 10px 4px 6px;border-radius:14px;background:var(--bg);box-shadow:0 0 0 1px rgba(255,255,255,.14),0 6px 18px rgba(0,0,0,.35);
     cursor:grab;touch-action:none;user-select:none;-webkit-user-select:none;text-align:left}
  .p *{box-sizing:border-box}
  .p.drag,.p.drag *{cursor:grabbing!important}
  .p[data-s=muted]{--c:#f2b53a}.p[data-s=unmuted]{--c:#35d46c;--bg:rgba(11,74,38,.96)}.p[data-s=hangup],.p[data-s=ending]{--c:#ff6b5e}
  .p[data-s=down]{--c:#ff6b5e;--bg:rgba(112,22,18,.96)}
  .p[data-dry]{box-shadow:0 6px 18px rgba(0,0,0,.35);outline:1px dashed #b9bdc7;outline-offset:-1px}
  button{font:inherit;color:inherit;cursor:pointer;border:0;background:none;padding:0;margin:0}
  button:focus-visible{outline:2px solid #8cc4ff;outline-offset:1px}
  .head{display:flex;align-items:center;gap:6px}
  .grip{color:#8f95a3;font-size:13px;line-height:1;padding:3px 1px;border-radius:4px;cursor:grab}
  .badge{cursor:pointer;display:flex;align-items:center;gap:6px;font-weight:700;font-size:11px;letter-spacing:.06em;white-space:nowrap;color:var(--c)}
  .p[data-s=unmuted] .badge,.p[data-s=down] .badge{color:#fff}
  .ic{width:9px;height:9px;border-radius:50%;background:var(--c);flex:none}
  .p[data-s=muted] .ic{height:4px;border-radius:1px}
  .p[data-s=hangup] .ic,.p[data-s=ending] .ic{border-radius:2px}
  .p[data-s=off] .ic{background:none;border:2px solid var(--c)}
  .p[data-s=down] .ic{border-radius:0;clip-path:polygon(50% 0,100% 100%,0 100%);width:11px;height:10px;background:#fff}
  .p[data-s=down] .ic,.p[data-s=ending] .ic{animation:blink 1s steps(2,start) infinite}
  @keyframes blink{to{opacity:.25}}
  @media (prefers-reduced-motion:reduce){.ic{animation:none!important}}
  /* closed details are clipped, not display:none: the transcript stays a live region for screen readers */
  .more{position:absolute;top:100%;left:0;width:290px;max-width:96vw;padding-top:5px;clip-path:inset(50%);pointer-events:none}
  .p[data-fx] .more{left:auto;right:0}
  .p[data-fy] .more{top:auto;bottom:100%;padding:0 0 5px}
  .p:not(.drag,.shut):is(:hover,.open,:has(:focus-visible)) .more{clip-path:none;pointer-events:auto}
  /* switches sit next to the badge in both directions, so a growing reason or transcript never moves them under the pointer */
  .box{display:flex;flex-direction:column;background:var(--bg);border-radius:10px}
  .p[data-fy] .box{flex-direction:column-reverse}
  .info{padding:0 9px 7px;color:#c3c7d1;overflow-wrap:anywhere}
  .p[data-fy] .info{padding:7px 9px 0}
  .p[data-s=unmuted] .info,.p[data-s=down] .info{color:#fff}
  .ctl{display:flex;flex-wrap:wrap;gap:4px;padding:7px 9px}
  .ctl button{border-radius:6px;padding:2px 7px;white-space:nowrap;border:1px dashed #8f95a3;color:#d4d7df}
  .ctl button[aria-pressed=true]{border:1px solid rgba(255,255,255,.55);background:rgba(255,255,255,.17);color:#fff;font-weight:600}
  .ctl button:hover{background:rgba(255,255,255,.25)}
  .tx{display:flex;flex-direction:column;justify-content:flex-end;overflow:hidden;max-height:9.5em;font-size:11.5px;margin-top:5px;color:#eef0f4}
  .tx:empty{display:none}
  .l{margin-top:2px}.l.partial{color:#b9bdc7;font-style:italic}.en{color:#a9d4ff;padding-left:10px}
</style>
<div class="p" role="region" aria-label="Automute">
  <div class="head">
    <button class="grip" aria-label="Move panel: drag, or use arrow keys. Double-click resets." title="Drag to move · double-click resets">⠿</button>
    <div class="badge" title="Click to keep details open"><i class="ic" aria-hidden="true"></i><span class="st" role="status"></span></div>
  </div>
  <div class="more"><div class="box">
    <div class="ctl">
      <button class="mute" title="Off = dry run: audio is never muted, shows WOULD MUTE instead"></button>
      <button class="hang" title="Off = dry run: shows WOULD HANG UP instead of clicking End call"></button>
      <button class="tog" title="Turn automute on/off (⌥⇧M)"></button>
    </div>
    <div class="info"><div class="why"></div><div class="tx" aria-live="polite"></div></div>
  </div></div>
</div>`;
const el = (c) => root.querySelector(c);
const panel = el('.p');
panel.onmousedown = (e) => e.preventDefault();  // a mouse press never takes focus: a later Space must not flip a hidden switch
el('.tog').onclick = () => chrome.storage.local.set({enabled: !enabled});
el('.mute').onclick = () => chrome.storage.local.set({mute: !mute});
el('.hang').onclick = () => chrome.storage.local.set({hangup: !hangup});
el('.badge').onclick = () => { panel.classList.remove('shut'); panel.classList.toggle('open'); };  // keyboard: focusing the grip shows the details
addEventListener('pointerdown', (e) => { if (!e.composedPath().includes(host)) panel.classList.remove('open'); }, true);
// Escape closes the details without moving the pointer or focus out of the panel (WCAG 1.4.13); they return on the next hover or focus move.
addEventListener('keydown', (e) => {
  if (e.key !== 'Escape') return;
  if (root.activeElement) el('.grip').focus();
  panel.classList.remove('open'); panel.classList.add('shut');
}, true);
for (const t of ['pointerenter', 'pointerleave', 'focusin']) panel.addEventListener(t, () => panel.classList.remove('shut'));

// Hold anywhere on the panel and move it. A press that travels < 5 px stays a normal click. Spot is saved in storage ('pos').
let pos = null;  // wanted spot (null = top center); what is shown is clamped, so a shrunk window doesn't overwrite it
function place() {
  const W = document.documentElement.clientWidth, H = innerHeight, w = panel.offsetWidth, h = panel.offsetHeight;
  if (!w) return;
  const clamp = (n, max) => Math.min(Math.max(n, 0), Math.max(max, 0));
  const x = clamp(pos ? pos.x : (W - w) / 2, W - w), y = clamp(pos ? pos.y : 0, H - h);
  host.style.left = x + 'px'; host.style.top = y + 'px';
  panel.toggleAttribute('data-fx', x + w / 2 > W / 2); panel.toggleAttribute('data-fy', y + h / 2 > H / 2);  // details open inward
}
const here = () => { const r = panel.getBoundingClientRect(); return {x: r.left, y: r.top}; };
const savePos = () => chrome.storage.local.set({pos});
let swallow = false;  // the click that ends a drag
panel.addEventListener('pointerdown', (e) => {
  if (e.button !== 0 || !e.isPrimary) return;
  const from = here(), sx = e.clientX, sy = e.clientY; let moved = false;
  const move = (ev) => {
    if (ev.pointerId !== e.pointerId) return;
    if (!ev.buttons) return up(ev);  // release was missed
    const dx = ev.clientX - sx, dy = ev.clientY - sy;
    if (!moved && Math.hypot(dx, dy) < 5) return;
    if (!moved) { moved = true; panel.classList.add('drag'); panel.classList.remove('open'); try { panel.setPointerCapture(e.pointerId); } catch {} }
    ev.preventDefault(); pos = {x: from.x + dx, y: from.y + dy}; place();
  };
  const up = (ev) => {
    if (ev.pointerId !== e.pointerId) return;
    removeEventListener('pointermove', move, true); removeEventListener('pointerup', up, true); removeEventListener('pointercancel', up, true);
    if (!moved) return;
    swallow = true; setTimeout(() => { swallow = false; });
    panel.classList.remove('drag'); pos = here(); place(); savePos();
  };
  addEventListener('pointermove', move, true); addEventListener('pointerup', up, true); addEventListener('pointercancel', up, true);
});
panel.addEventListener('click', (e) => { if (swallow) { e.stopPropagation(); e.preventDefault(); } }, true);
el('.grip').ondblclick = () => { pos = null; place(); savePos(); };
el('.grip').addEventListener('keydown', (e) => {
  const d = {ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1]}[e.key];
  if (!d) return;
  e.preventDefault(); e.stopPropagation();
  const s = e.shiftKey ? 50 : 10, at = here(); pos = {x: at.x + d[0] * s, y: at.y + d[1] * s}; place(); pos = here(); savePos();
});
// the page never sees presses or clicks that belong to the panel
for (const t of ['pointerdown', 'pointerup', 'mousedown', 'mouseup', 'click', 'dblclick']) host.addEventListener(t, (e) => e.stopPropagation());
new ResizeObserver(place).observe(panel);
addEventListener('resize', place);
chrome.storage.local.get('pos').then((s) => { pos = s.pos || null; place(); });
(document.body ? Promise.resolve() : new Promise((r) => addEventListener('DOMContentLoaded', r))).then(() => document.body.append(host));

const put = (n, text) => { if (n.textContent !== text) n.textContent = text; };  // render runs 4x a second: don't re-announce
function render() {
  const live = Date.now() - lastBeat < 3000 && beat.capturing;
  const [cls, label, sub] =
    !live ? ['down', 'NOT CAPTURING', err || 'click the Automute toolbar icon (⌥⇧A) on this tab — audio passes through'] :
    forceEnd ? ['ending', 'ENDING', 'key 0: muted until the call ends'] :
    down || !beat.up ? ['down', 'BRIDGE DOWN', 'audio unmuted — start: python3 live.py'] :
    !enabled ? ['off', 'OFF', 'all call audio passes through, no hang-ups'] :
    wouldHang && !hangup && why !== 'key 0' ? ['hangup', 'WOULD HANG UP', `dry run · ${why}`] :
    state === 'muted' && !mute ? ['muted', 'WOULD MUTE', `dry run, you hear everything · ${why}`] :
    [state, {muted: 'MUTED', unmuted: 'LIVE', hangup: 'HUNG UP'}[state], why];
  panel.dataset.s = cls; put(el('.st'), label); put(el('.why'), sub || '');
  panel.toggleAttribute('data-dry', enabled && !(mute && hangup) && cls !== 'down');  // dashed edge: something is still a dry run
  const sw = (s, on, text) => { put(el(s), text); el(s).setAttribute('aria-pressed', on); };
  sw('.tog', enabled, enabled ? 'On' : 'Off');
  sw('.mute', mute, mute ? 'Mute: real' : 'Mute: dry run');
  sw('.hang', hangup, hangup ? 'Hang-up: real' : 'Hang-up: dry run');
  const sig = JSON.stringify(lines.slice(-6)); if (sig === render.sig) return;  // unchanged: don't make screen readers re-announce
  render.sig = sig; const tx = el('.tx'); tx.replaceChildren();
  for (const l of lines.slice(-6)) {
    const d = document.createElement('div'); d.className = 'l' + (l.final ? '' : ' partial'); d.textContent = l.text; tx.append(d);
    if (l.en) { const e = document.createElement('div'); e.className = 'en'; e.textContent = l.en; tx.append(e); }
  }
}

// ---------- dialer DOM -> bridge ----------
function readDom() {
  const st = $('[data-testid="call-status"]');
  const after = (sel) => st && [...document.querySelectorAll(sel)].find((x) => st.compareDocumentPosition(x) & Node.DOCUMENT_POSITION_FOLLOWING);
  // call-origin now also shows on outbound calls (2026-11-30: 20 silent outbound calls unmuted as "inbound"): require inbound wording
  const origin = $('[data-testid="call-origin"]')?.textContent.trim() || '';
  if (origin !== lastOrigin) { lastOrigin = origin; if (origin) chrome.runtime.sendMessage({to: 'log', text: 'call-origin: ' + origin.slice(0, 120)}).catch(() => {}); }
  const d = {connected: /\bconnected\b/i.test(st?.textContent || ''), inbound: /inbound|incoming|called you|calling you|callback|call back/i.test(origin),
             name: after('.v8-name, .text-xl')?.textContent.trim() || '', phone: after('a[href^="tel:"]')?.getAttribute('href').slice(4) || ''};
  if (JSON.stringify(d) !== JSON.stringify(dom) || Date.now() - sentAt > 2000) {
    if (`${d.name}|${d.phone}` !== `${dom.name}|${dom.phone}` || (d.connected && !dom.connected)) { lines = []; wouldHang = false; }
    if (!d.connected) { hungCid = 0; if (!endBtns().length) forceEnd = false; }  // not while End call is still there (Connecting)
    dom = d; sentAt = Date.now(); chrome.runtime.sendMessage({to: 'off', type: 'dom', ...d}).catch(() => {});
    sendCfg();
  }
}
// Mic in this tab only: muted exactly while the call audio is really muted; anything off -> mic on.
addEventListener('message', (e) => { if (e.source === window && e.data?.automuteMicLog) chrome.runtime.sendMessage({to: 'log', text: e.data.automuteMicLog}).catch(() => {}); });
const micMuted = () => forceEnd || Date.now() - lastBeat < 3000 && beat.capturing && beat.up && !down &&
  enabled && mute && state !== 'unmuted';  // between calls too (state 'muted', no call)
setInterval(() => { readDom(); render(); window.postMessage({automuteMic: !!micMuted(), automuteNoise: noiseOk && ending > 0 && endBtns().every((b) => b.disabled)}, location.origin); }, 250);

// Maestro's inactivity prompt ("Still on this call? No sound from either side. Ending call and leaving the pool in Ns… Continue or
// Voicemail"; wording may vary). Its End/Continue are not always <button>s (text, link, icon), so match any visible element by its own
// text/aria-label/title and dispatch a click on it. Muted call -> End (top End call button first, then any "End" anywhere on the page);
// live call -> Continue. Voicemail is never clicked.
let promptSeen = null, promptAt = 0;
const PROMPT = /still on this call|no sound|can.?t hear|no activity|inactiv|leaving the pool|ending call/i;
const shown = (x) => (x.offsetParent || x.getClientRects().length) && getComputedStyle(x).visibility !== 'hidden' && !x.closest('[aria-hidden="true"]');
const usable = (x) => !x.disabled && x.getAttribute('aria-disabled') !== 'true';  // greyed out: clicking does nothing, wait for it
const label = (x) => [x.textContent, x.getAttribute('aria-label'), x.title].map((t) => (t || '').replace(/\s+/g, ' ').trim());
const clickIt = (x) => x.dispatchEvent(new MouseEvent('click', {bubbles: true, cancelable: true, view: window}));
function byLabel(root, re) {  // deepest visible elements with one label (text, aria-label or title) that matches in full
  const hit = [...root.querySelectorAll('*')].filter((x) => shown(x) && label(x).some((t) => t && re.test(t)));
  return hit.filter((x) => !hit.some((y) => y !== x && x.contains(y)));
}
const END = /^(end( the)? call|end|hang ?up)$/i, VM = /voice ?mail/i;
function silencePrompt() {
  const live = Date.now() - lastBeat < 3000 && beat.capturing && beat.up && !down;
  if (!enabled || !live || !dom.connected || Date.now() - promptAt < 500 || !PROMPT.test(document.body.textContent)) return;
  let box = null;  // container of the prompt wording (<600 chars of text) that holds Continue AND Voicemail: notes/transcript text can't pass
  const tw = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n; (n = tw.nextNode()); ) {
    if (!PROMPT.test(n.nodeValue) || !n.parentElement || !shown(n.parentElement)) continue;
    let x = n.parentElement; for (let i = 0; i < 8 && x.parentElement && x.parentElement.textContent.length < 600; i++) x = x.parentElement;
    if (byLabel(x, /^continue\b/i).length && byLabel(x, VM).length) { box = x; break; }
  }
  if (!box) return;
  if (box !== promptSeen) { promptSeen = box; chrome.runtime.sendMessage({to: 'log', text: 'inactivity prompt: ' + box.outerHTML.slice(0, 1500)}).catch(() => {}); }
  let what;
  if (state === 'unmuted') { const c = byLabel(box, /^continue\b/i).filter((x) => usable(x) && !label(x).some((t) => VM.test(t))); c.forEach(clickIt); what = `Continue (${c.length})`; if (!c.length) return; }
  else {
    const top = hangUp('inactivity prompt');  // the normal End call button; waits (with noise) while it is greyed out
    const e = byLabel(box, END).filter((x) => usable(x) && !label(x).some((t) => VM.test(t)));  // the prompt's own End, scoped to the prompt
    e.forEach(clickIt); what = `End call (top ${top}, prompt ${e.length})`;
    if (!top && !e.length) return;  // nothing clickable yet (greyed out): look again in 500 ms
  }
  promptAt = Date.now() + 1500;  // clicked: don't repeat for 2 s
  chrome.runtime.sendMessage({to: 'log', text: `inactivity prompt: clicked ${what} (${state})`}).catch(() => {});
}
setInterval(silencePrompt, 500);

// Still not unmuted 10 s after the call starts ("Connecting…" or "Connected") -> End call, once per call (user rule 2026-12-01). Like the prompt: ignores hang-up dry run.
// Clock starts when the call is connected AND the bridge is live (a bridge restart mid-call restarts it).
// Skipped on a dead capture (exact zeros for 5 s+: the bridge keeps those muted, real people included) and in mute dry run.
const MUTED_MAX = 10000;
let connAt = 0, timedOut = 0;
function mutedTimeout() {
  const live = Date.now() - lastBeat < 3000 && beat.capturing && beat.up && !down;
  const connecting = /^\s*connecting/i.test($('[data-testid="call-status"]')?.textContent || '');  // stuck there counts too
  if (!(dom.connected || connecting) || !live) { connAt = 0; return; }
  connAt ||= Date.now();
  if (!enabled || !mute || state === 'unmuted' || (dom.connected && beat.quietMs > 5000) || Date.now() - connAt < MUTED_MAX || timedOut === connAt) return;
  timedOut = connAt;
  chrome.runtime.sendMessage({to: 'log', text: `not unmuted after ${MUTED_MAX / 1000} s: ${hangUp('muted timeout') ? 'ending call' : 'no End call button found'}`}).catch(() => {});
}
setInterval(mutedTimeout, 250);

// End call. Maestro keeps the button greyed out until it hears audio (about 10 s into a call), so if it is disabled, send noise on the
// call line (mic.js swaps it in) and click the moment it enables. At most one at a time, gives up after 20 s or when the call changes.
const endBtns = () => [...document.querySelectorAll('[data-testid^="end-call-"]')].filter((b) => b.offsetParent);
let ending = 0, noiseOk = true, endDeadline = 0, forceEnd = false;  // forceEnd: key 0, call audio + mic muted until the call is gone
function hangUp(why, {noise = true, wait = 20000} = {}) {
  if (!endBtns().length) return false;
  if (ending) { noiseOk = noiseOk && noise; endDeadline = Math.max(endDeadline, Date.now() + wait); return true; }  // already running: merge (key 0 must not lose its no-noise / long wait)
  const key = dom.name, t0 = ending = Date.now(); noiseOk = noise; endDeadline = t0 + wait;
  const done = (what, ok) => { clearInterval(iv); ending = 0; if (!ok && forceEnd) { forceEnd = false; sendCfg(); } chrome.runtime.sendMessage({to: 'log', text: `${why}: ${what} after ${Date.now() - t0} ms`}).catch(() => {}); };
  const tryEnd = () => {
    const b = endBtns().find((x) => !x.disabled);
    if (b) { b.click(); return done('clicked End call', true); }
    if (!endBtns().length || key !== dom.name) return done('call gone');
    if (Date.now() > endDeadline) {
      const k0 = forceEnd; done('End call stayed disabled, gave up');
      if (k0) chrome.runtime.sendMessage({to: 'off', type: 'unhang'}).catch(() => {});  // call still up: give it back
    }
  };
  const iv = setInterval(tryEnd, 100); tryEnd();
  return true;
}

const sendCfg = () => chrome.runtime.sendMessage({to: 'off', type: 'cfg', enabled, mute, force: forceEnd}).catch(() => {});

let hungCid = 0;
function endCall(key) {
  if (!enabled || key !== `${dom.name}|${dom.phone}` || !dom.connected) return; // stale decision for an earlier call
  if (!hangup) { wouldHang = true; return; }
  if (hungCid !== cid && hangUp('hang-up')) hungCid = cid;  // repeated hangup states must not restart the noise window; reset between calls
}

chrome.runtime.onMessage.addListener((m) => {
  if (m.type === 'beat') { lastBeat = Date.now(); beat = m; if (m.up) down = false; }
  if (m.type === 'down') down = true;
  if (m.type === 'error') err = m.text;
  if (m.type === 'state') { if (m.cid !== cid) { cid = m.cid; lines = []; } state = m.state; why = m.why; if (m.state === 'hangup') endCall(m.key); }
  if (m.type === 'tx' && m.cid === cid) {
    const i = lines.findIndex((l) => l.id === m.id);
    if (i >= 0) Object.assign(lines[i], m); else lines.push(m);
  }
  if (m.type === 'tr') { const l = lines.find((l) => l.id === m.id); if (l) l.en = m.en; }
  render();
});

chrome.storage.local.get(['enabled', 'hangup', 'mute']).then((s) => { enabled = s.enabled ?? true; hangup = s.hangup ?? false; mute = s.mute ?? false; render(); });
chrome.storage.onChanged.addListener((c) => {
  if (c.enabled) enabled = c.enabled.newValue;
  if (c.hangup) hangup = c.hangup.newValue;
  if (c.mute) mute = c.mute.newValue;
  sendCfg();
  render();
});

// Key 0 (not while typing): mute the call audio and the mic, then End call as soon as Maestro lets us (no noise, waits up to 2 min).
addEventListener('keydown', (e) => {
  const t = e.composedPath()[0] || e.target;
  if (e.key !== '0' || e.repeat || e.isComposing || e.ctrlKey || e.metaKey || e.altKey || t.isContentEditable || t.getAttribute?.('role') === 'textbox' || /^(input|textarea|select)$/i.test(t.tagName)) return;
  if (!endBtns().length) return;
  forceEnd = true; sendCfg();
  hangUp('key 0', {noise: false, wait: 120000});
  chrome.runtime.sendMessage({to: 'log', text: 'key 0: muted, ending call'}).catch(() => {});
}, true);
