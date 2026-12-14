// node tests/test_offscreen.js: a re-capture must leave one live audio context and one socket.
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const ctxs = [], sockets = [], tracks = [];
let listen;
const node = () => ({connect: (x) => x, gain: {value: 0, setTargetAtTime() {}}, port: {}});
const sandbox = {
  console, setTimeout, setInterval: () => {}, fetch: () => Promise.resolve(),
  chrome: {runtime: {sendMessage: () => Promise.resolve(), onMessage: {addListener: (f) => { listen = f; }}}},
  navigator: {mediaDevices: {getUserMedia: async () => { const t = {}; tracks.push(t); return {getAudioTracks: () => [t]}; }}},
  AudioContext: class {
    constructor() { ctxs.push(this); this.sampleRate = 48000; this.closed = false; this.audioWorklet = {addModule: async () => {}}; }
    createGain() { return node(); }
    createMediaStreamSource() { return node(); }
    close() { this.closed = true; }
  },
  AudioWorkletNode: class { constructor() { return node(); } },
  WebSocket: class { constructor() { sockets.push(this); } send() {} },
};
vm.runInNewContext(fs.readFileSync(__dirname + '/../extension/offscreen.js', 'utf8'), sandbox);
const start = () => listen({to: 'off', type: 'start', streamId: 'x'});
const tick = () => new Promise((r) => setTimeout(r, 10));
(async () => {
  start(); start(); await tick();
  assert.strictEqual(ctxs.length, 1, 'two quick starts capture once');
  for (let i = 0; i < 2; i++) { tracks.at(-1).onended(); start(); await tick(); }
  assert.strictEqual(ctxs.filter((c) => !c.closed).length, 1, 'ended captures are closed');
  assert.strictEqual(sockets.length, 1, 'one socket');
  console.log('ok');
})().catch((e) => { console.error(e.message); process.exit(1); });
