const assert = require('node:assert');
const http = require('node:http');
const h = require('./server.js');

const tracks = h.load();
for (const t of tracks) {
  const v = h.view(t);
  assert(v.what && v.opener.say && v.questions.length, t.slug);
  const p = h.practicePrompt(t);
  assert(!p.includes(v.opener.say) && !/closes on/.test(p), t.slug);
}
assert.deepStrictEqual(h.parseReply('junk\nprice question|careful|Q1,Q2|"Fair one. Tuesday or Thursday?"|wants a price.').answered, ['Q1', 'Q2']);
assert.strictEqual(h.parseReply('tag: email ask|mood: good|answered: -|say: Hi.|meaning: x').mood, 'good');
assert.strictEqual(h.parseReply('tag|mood|answered|say|meaning'), undefined);
for (const s of ['please stop calling me', "don't call here again", 'take us off your list', 'remove my number']) assert(h.DNC.test(s), s);
for (const s of ['we do not call it that', "don't call it a problem", 'take me through it']) assert(!h.DNC.test(s), s);

// server flow with a fake model
const sent = [];
let answer;
const server = h.createServer({ llm: (_, reply) => { answer = reply; return { alive: true, send: x => sent.push(x), kill() {} }; } });
server.listen(0, '127.0.0.1', async () => {
  const base = 'http://127.0.0.1:' + server.address().port;
  const post = (url, body, headers = {}) => fetch(base + url, { method: 'POST', headers: { 'Content-Type': 'application/json', ...headers }, body: JSON.stringify(body) }).then(r => r.status);
  const events = [];
  const stream = http.get(base + '/events', res => res.on('data', d => events.push(...String(d).split('\n\n').filter(Boolean).map(x => JSON.parse(x.slice(6))))));
  const wait = () => new Promise(r => setTimeout(r, 50));
  const heard = (who, utt, text, final = true) => post('/coach/heard', { call: 'c', who, utt, rev: 1, text, final });
  await wait();
  assert.strictEqual(await post('/pick', { slug: tracks[0].slug }, { Origin: 'http://evil.test' }), 403);
  assert.strictEqual(await post('/pick', { slug: 'nope' }), 400);
  await post('/pick', { slug: tracks[0].slug });
  assert.strictEqual(sent.length, 1);  // warm-up
  answer('ok');
  sent.length = 0;
  await heard('me', 0, 'hello');
  assert.strictEqual(sent.length, 0);
  await heard('them', 0, 'how much', false);
  await heard('them', 0, 'how much is it');
  assert.deepStrictEqual(sent, ['me: hello\nthem: how much is it']);
  await heard('them', 1, 'and who are you');
  assert.strictEqual(sent.length, 1);  // one at a time
  answer('price question|careful|-|Fair one.|wants price');
  assert.strictEqual(sent[1], 'them: and who are you');
  await heard('them', 2, 'stop calling me', false);
  answer('other|good|-|Great.|fine');
  await wait();
  const lines = events.filter(e => e.type === 'line');
  assert.deepStrictEqual(lines.map(l => l.tag), ['price question', 'stop calling']);  // do-not-call stays on top
  await post('/reset', {});
  await wait();
  assert(events.at(-1).type === 'reset' && events.at(-1).gen > lines[0].gen);
  stream.destroy();
  server.closeAllConnections();
  server.close(() => console.log(`ok (${tracks.length} clients)`));
});
