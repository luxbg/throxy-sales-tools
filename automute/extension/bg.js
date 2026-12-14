const log = (...a) => fetch('http://127.0.0.1:8765/log', {method: 'POST', mode: 'no-cors', body: 'bg ' + a.join(' ')}).catch(() => {});
log('service worker up');
// Starts tab capture (needs the toolbar click / shortcut) and relays offscreen -> dialer tab messages.
async function start(tab, retry = true) {
  const say = (text) => { log('tab', tab?.id, tab?.url, text); chrome.tabs.sendMessage(tab.id, {type: 'error', text}).catch((e) => log('say failed', e.message)); };
  say('starting capture…');
  if (tab.url && !tab.url.startsWith('https://app.maestro.throxy.com/')) return;
  try {
    if (!(await chrome.offscreen.hasDocument()))
      await chrome.offscreen.createDocument({url: 'offscreen.html', reasons: ['USER_MEDIA'], justification: 'Gate the dialer tab audio'});
    const streamId = await chrome.tabCapture.getMediaStreamId({targetTabId: tab.id});
    await chrome.storage.session.set({tabId: tab.id});
    chrome.runtime.sendMessage({to: 'off', type: 'start', streamId});
  } catch (e) {
    // Maestro tab reloaded while capturing: the old stream stays "active" but silent (2026-12-01 15:18: every call unmuted at 2 s).
    // Closing the offscreen document ends it; then capture again.
    if (retry && /active stream/i.test(e.message)) { say('stale capture, restarting…'); await chrome.offscreen.closeDocument().catch(() => {}); return start(tab, false); }
    say('capture failed: ' + e.message);
  }
}
chrome.action.onClicked.addListener((tab) => { log('icon click'); start(tab); });
chrome.runtime.onInstalled.addListener(() => chrome.contextMenus.create(
  {id: 'start', title: 'Start Automute on this tab', contexts: ['all'], documentUrlPatterns: ['https://app.maestro.throxy.com/*']}));
chrome.contextMenus.onClicked.addListener((_, tab) => { log('menu click'); start(tab); });  // Dia may hide the toolbar icon / eat ⌥⇧A

chrome.commands.onCommand.addListener(async (cmd) => {
  log('command', cmd);
  if (cmd !== 'toggle') return;
  const {enabled = true} = await chrome.storage.local.get('enabled');
  chrome.storage.local.set({enabled: !enabled});
});

chrome.runtime.onMessage.addListener((m) => {
  if (m.to === 'log') return log('page', m.text);
  if (m.to !== 'tab') return;
  chrome.storage.session.get('tabId').then(({tabId}) => tabId && chrome.tabs.sendMessage(tabId, m).catch(() => {}));
});
