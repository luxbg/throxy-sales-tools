// Hands-off test call: replays a recorded call through transcription into the coach, with sound.
// node test-call.js [--quiet]     replay of a recorded call
// node test-call.js --live        practice call: Mac sound = prospect, your mic = you (headphones)
// Ctrl-C stops. Dashboard: http://127.0.0.1:8142 (live practice uses the client picked there; the replay is Axya)
const { spawn } = require('child_process');
const T = __dirname, LIVE = process.argv.includes('--live'), STT = T + (LIVE ? '/automute-26' : '/automute-coach-stt'), URL = 'http://127.0.0.1:8142';
const WAV = T + '/automute/live_calls/20261207-205857-Alex-Wilshire_+16176157781.wav';
const post = (path, body) => fetch(URL + '/coach/' + path, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) });
const kids = [];
const run = (cmd, args, opts) => { const p = spawn(cmd, args, opts); kids.push(p); p.on('error', e => { console.error(cmd + ': ' + e.message); stop(1); }); return p; };
const stop = code => { kids.forEach(p => p.kill()); process.exit(code); };
process.on('SIGINT', () => stop(0));

(async () => {
  if (!await fetch(URL).catch(() => null)) {
    run('node', [T + '/dashboard-coach-ui/coach.js', '--port', '8142', '--llm'], { stdio: 'ignore' });
    for (let i = 0; i < 50 && !await fetch(URL).catch(() => null); i++) await new Promise(r => setTimeout(r, 100));
  }
  await post('call', { call: 'practice', state: 'end' });
  if (!LIVE) await post('client', { slug: 'axya' }); // live practice follows whatever client the dashboard shows

  if (LIVE) { // Ctrl-C reaches the child too: it sends "call end" and exits, which stops us
    process.removeAllListeners('SIGINT'); process.on('SIGINT', () => {});
    run(STT + '/native/.build/release/automute-bridge', ['--home', STT, '--coach-port', '8142', 'coach-live'], { stdio: 'inherit' }).on('exit', code => stop(code ?? 1));
    return;
  }
  const events = await fetch(URL + '/coach/events'); // subscribe before replay so audio starts with the call
  const replay = run(STT + '/native/.build/release/automute-bridge', ['--home', STT, '--coach-port', '8142', 'coach-replay', WAV], { stdio: 'inherit' });
  replay.on('exit', code => stop(code ?? 1));
  console.log('Loading transcription model, then the call starts...');
  let seen = '';
  for await (const chunk of events.body) {
    seen += Buffer.from(chunk).toString();
    if (!/"type":"reset","call":"[^"]+-1"/.test(seen)) continue;
    if (!process.argv.includes('--quiet')) run('afplay', [WAV], { stdio: 'inherit' });
    break;
  }
})().catch(e => { console.error(e.message); stop(1); });
