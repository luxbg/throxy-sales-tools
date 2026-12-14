// Runs in the dialer page (MAIN world, before Maestro's code): gates the page's own mic tracks, nothing else.
// Muted only while content.js keeps saying so; any silence from it (crash, reload, disable) turns the mic back on.
// Twilio sets track.enabled itself at call start (its own mute), so we own the setter: real = Twilio's wish && !muted.
(() => {
  const tracks = new Map();  // track -> the page's (Twilio's) wanted enabled value
  const prop = Object.getOwnPropertyDescriptor(MediaStreamTrack.prototype, 'enabled');
  let muted = false, lastMsg = 0;
  const report = (why) => window.postMessage({automuteMicLog: `${why}: ${tracks.size} track(s), muted=${muted}`}, location.origin);
  const apply = () => {
    for (const [t, want] of tracks) if (t.readyState === 'live') prop.set.call(t, want && !muted); else tracks.delete(t);
  };
  const add = (t) => {
    if (t.kind !== 'audio' || tracks.has(t)) return t;
    tracks.set(t, prop.get.call(t));
    Object.defineProperty(t, 'enabled', {configurable: true,
      get: () => tracks.get(t) ?? prop.get.call(t),
      set: (v) => { tracks.set(t, !!v); prop.set.call(t, !!v && !muted); }});
    prop.set.call(t, tracks.get(t) && !muted);
    return t;
  };

  const gum = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
  // Echo cancellation off: on a headset there is no echo, and Dia's canceller cut ~86% of the user's voice while the lead talked (2026-11-30).
  const noAec = (a) => a === true ? {echoCancellation: false} : !a || typeof a !== 'object' ? a
    : a.mandatory || a.optional ? {...a, mandatory: {...a.mandatory, googEchoCancellation: false}} : {...a, echoCancellation: false};  // legacy constraints can't mix with standard keys
  navigator.mediaDevices.getUserMedia = async (c) => { const s = await gum(c && {...c, audio: noAec(c.audio)}); s.getAudioTracks().forEach(add); report(`page got mic (echo cancellation ${s.getAudioTracks()[0]?.getSettings().echoCancellation})`); return s; };
  // shortcut: temporary call-quality log (Dia's own WebRTC stats, what Twilio reports receiving from us), remove once the breakup is explained.
  const pcs = new Set(), Native = window.RTCPeerConnection, prev = new Map();
  window.RTCPeerConnection = new Proxy(Native, {construct(T, args, nt) { const pc = Reflect.construct(T, args, nt); pcs.add(pc); return pc; }});
  setInterval(async () => {
    for (const pc of pcs) {
      if (pc.connectionState === 'closed') { pcs.delete(pc); continue; }
      if (pc.connectionState !== 'connected') continue;
      const st = await pc.getStats(), by = (t) => [...st.values()].filter((x) => x.type === t);
      const out = by('outbound-rtp').find((x) => x.kind === 'audio'), rin = by('remote-inbound-rtp').find((x) => x.kind === 'audio'),
            inb = by('inbound-rtp').find((x) => x.kind === 'audio'), cp = by('candidate-pair').find((x) => x.nominated && x.state === 'succeeded'),
            loc = cp && st.get(cp.localCandidateId), p = prev.get(pc) || {};
      const d = (k, v) => v == null || p[k] == null ? '?' : v - p[k];
      report(`rtc out: sent ${d('ps', out?.packetsSent)} pkts, Twilio got: lost ${rin?.packetsLost ?? '?'} total (${((rin?.fractionLost ?? 0) * 100).toFixed(1)}% now), jitter ${rin?.jitter != null ? Math.round(rin.jitter * 1000) : '?'} ms, rtt ${rin?.roundTripTime != null ? Math.round(rin.roundTripTime * 1000) : '?'} ms`
        + ` | in: lost ${d('il', inb?.packetsLost)}, concealed ${d('ic', inb?.concealedSamples)} samples, jitter ${inb?.jitter != null ? Math.round(inb.jitter * 1000) : '?'} ms`
        + ` | path ${loc?.candidateType}/${loc?.protocol}${loc?.relayProtocol ? '/' + loc.relayProtocol : ''} ${loc?.networkType ?? ''}, rtt ${cp?.currentRoundTripTime != null ? Math.round(cp.currentRoundTripTime * 1000) : '?'} ms, out bitrate ${cp?.availableOutgoingBitrate ?? '?'}`);
      prev.set(pc, {ps: out?.packetsSent, il: inb?.packetsLost, ic: inb?.concealedSamples});
    }
  }, 2000);

  // Maestro greys out End call until it hears audio: while content.js asks, put noise on the call line (the senders) instead of the mic.
  let nctx, ntrack; const swapped = new Map();
  const noise = (on) => {
    if (on && !swapped.size) {
      nctx ||= new AudioContext(); nctx.resume();
      if (!ntrack) {
        const b = nctx.createBuffer(1, nctx.sampleRate, nctx.sampleRate), d = b.getChannelData(0), src = nctx.createBufferSource(), dst = nctx.createMediaStreamDestination();
        for (let i = 0; i < d.length; i++) d[i] = (Math.random() * 2 - 1) * 0.2;
        src.buffer = b; src.loop = true; src.connect(dst); src.start(); ntrack = dst.stream.getAudioTracks()[0];
      }
      for (const pc of pcs) for (const s of pc.getSenders()) if (s.track?.kind === 'audio') { swapped.set(s, s.track); s.replaceTrack(ntrack).catch(() => {}); }
      report('noise on');
    } else if (!on && swapped.size) { for (const [s, t] of swapped) s.replaceTrack(t).catch(() => {}); swapped.clear(); report('noise off'); }
  };
  const clone = MediaStreamTrack.prototype.clone;
  MediaStreamTrack.prototype.clone = function () { const c = clone.call(this); return tracks.has(this) ? add(c) : c; };

  report('mic.js loaded');
  addEventListener('message', (e) => {
    if (e.source !== window || typeof e.data?.automuteMic !== 'boolean') return;
    if (!lastMsg) report('page script connected');  // earlier reports fired before content.js was listening
    lastMsg = Date.now(); noise(!!e.data.automuteNoise);
    if (muted !== e.data.automuteMic) { muted = e.data.automuteMic; apply(); report('mic gate'); }
  });
  setInterval(() => { if (Date.now() - lastMsg > 1000) { noise(false); if (muted) { muted = false; apply(); report('fail safe'); } } }, 250); // fail safe
})();
