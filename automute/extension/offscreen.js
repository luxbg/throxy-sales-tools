// Owns the tab audio: capture -> GainNode -> speakers, and native-rate PCM -> bridge WebSocket.
let gain, ctx, ws, heardAt = 0, up = false, state = 'muted', enabled = true, mute = false, force = false, capturing = false;
const log = (...a) => fetch('http://127.0.0.1:8765/log', {method: 'POST', mode: 'no-cors', body: 'off ' + a.join(' ')}).catch(() => {});
const toTab = (m) => chrome.runtime.sendMessage({to: 'tab', ...m}).catch(() => {});

function apply() { // fail safe: no bridge or disabled = audio passes through
  if (gain) gain.gain.setTargetAtTime(!force && (!up || !enabled || !mute || state === 'unmuted') ? 1 : 0, ctx.currentTime, 0.01);
  if (force && up && state !== 'hangup') ws.send(JSON.stringify({type: 'hangup'}));  // key 0: bridge treats it as a hang-up (media resumes)
}

function chime() {
  [880, 1320].forEach((f, i) => {
    const o = ctx.createOscillator(), g = ctx.createGain(), t = ctx.currentTime + i * 0.12;
    o.frequency.value = f; g.gain.setValueAtTime(0.15, t); g.gain.exponentialRampToValueAtTime(0.001, t + 0.25);
    o.connect(g).connect(ctx.destination); o.start(t); o.stop(t + 0.3);
  });
}

function connect() {
  ws = new WebSocket('ws://127.0.0.1:8765/');
  ws.binaryType = 'arraybuffer';
  ws.onopen = () => { up = true; ws.send(JSON.stringify({type: 'rate', rate: ctx.sampleRate})); ws.send(JSON.stringify({type: 'cfg', enabled})); apply(); };
  ws.onmessage = (e) => {
    const m = JSON.parse(e.data);
    if (m.type === 'state') {
      if (m.state === 'unmuted' && state !== 'unmuted' && enabled && m.why !== 'no call') chime();
      state = m.state; apply();
    }
    toTab(m);
  };
  ws.onclose = () => { if (up) toTab({type: 'down'}); up = false; apply(); setTimeout(connect, 2000); };
}

async function start(streamId) {
  if (capturing) return;
  capturing = true;  // before the await: two quick starts must not both capture
  const stream = await navigator.mediaDevices.getUserMedia({audio: {mandatory: {chromeMediaSource: 'tab', chromeMediaSourceId: streamId}}})
    .catch((e) => { capturing = false; throw e; });
  ctx?.close();  // an ended capture's worklet kept sending silence into the socket (2026-12-10: audio 3x fast, every call unmuted)
  ctx = new AudioContext({latencyHint: 'interactive'});
  gain = ctx.createGain(); gain.gain.value = 1;
  ctx.createMediaStreamSource(stream).connect(gain).connect(ctx.destination);
  // PCM at the tab's native rate; the bridge resamples to 16 kHz. A separate 16 kHz AudioContext clicked at
  // every render block (84% of 512-sample frame edges in live_calls/, 2026-11-28).
  await ctx.audioWorklet.addModule('worklet.js');
  const node = new AudioWorkletNode(ctx, 'pcm');
  node.port.onmessage = (e) => { if (e.data.some((x) => x)) heardAt = Date.now(); if (up) ws.send(e.data.buffer); };
  ctx.createMediaStreamSource(stream).connect(node);
  stream.getAudioTracks()[0].onended = () => { capturing = false; gain = null; toTab({type: 'stopped'}); };
  apply();
  if (!ws) connect();  // one socket and one reconnect loop, whatever number of captures
  else if (up) ws.send(JSON.stringify({type: 'rate', rate: ctx.sampleRate}));
}

chrome.runtime.onMessage.addListener((m) => {
  if (m.to !== 'off') return;
  if (m.type === 'start') { log('start'); start(m.streamId).then(() => log('capturing')).catch((e) => { log('start failed', e.message); toTab({type: 'error', text: e.message}); }); }
  if (m.type === 'dom' && up) ws.send(JSON.stringify(m));
  if (m.type === 'unhang') { force = false; if (up) ws.send(JSON.stringify({type: 'unhang'})); apply(); }
  if (m.type === 'cfg') { // offscreen docs get no chrome.storage; the page script sends the settings
    if (m.enabled !== enabled && up) ws.send(JSON.stringify({type: 'cfg', enabled: m.enabled}));
    enabled = m.enabled; mute = m.mute; force = !!m.force; apply();
  }
});
setInterval(() => toTab({type: 'beat', capturing, up, state, quietMs: Date.now() - heardAt}), 1000);
