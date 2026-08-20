// LiveDub service worker.
// Owns the on/off state and hands the captured tab stream to the offscreen doc,
// which is the only place in MV3 that can hold an AudioContext and speak.

const OFFSCREEN_URL = 'offscreen.html';

let state = {
  running: false,
  tabId: null,
  status: 'idle',
  lastLine: '',
  error: ''
};

async function hasOffscreen() {
  const contexts = await chrome.runtime.getContexts({
    contextTypes: ['OFFSCREEN_DOCUMENT']
  });
  return contexts.length > 0;
}

async function ensureOffscreen() {
  if (await hasOffscreen()) return;
  await chrome.offscreen.createDocument({
    url: OFFSCREEN_URL,
    reasons: ['USER_MEDIA', 'AUDIO_PLAYBACK'],
    justification: 'Capture tab audio, transcribe it locally, and speak the translation.'
  });
}

async function closeOffscreen() {
  if (await hasOffscreen()) {
    await chrome.offscreen.closeDocument();
  }
}

const DEFAULTS = {
  serverUrl: 'ws://127.0.0.1:8765/ws',
  lmstudioUrl: 'http://127.0.0.1:1234/v1',
  lmstudioModel: 'local-model',
  targetLang: 'English',
  sourceLang: 'auto',
  translator: 'builtin',
  voiceName: '',
  neuralVoices: 'true',
  autoGender: 'true',
  voiceFemale: 'af_heart',
  voiceMale: 'am_michael',
  voiceSpeed: 1.0,
  genderMaleMax: 155,
  genderFemaleMin: 190,
  rate: 1.15,
  pitch: 1.0,
  volume: 1.0,
  duckVolume: 0.18,
  minSegment: 1.2,
  maxSegment: 7.0,
  silenceMs: 450,
  threshold: 0.012,
  maxQueue: 2
};

async function getSettings() {
  // Read EVERYTHING that's stored, not a fixed key list. Passing a key list
  // here silently drops any setting missing from it, which is how the voice
  // choices used to get lost on the way to the audio engine.
  const stored = await chrome.storage.local.get(null);
  return { ...DEFAULTS, ...stored };
}

async function start(tabId) {
  state.error = '';
  try {
    await ensureOffscreen();

    const streamId = await chrome.tabCapture.getMediaStreamId({
      targetTabId: tabId
    });

    const settings = await getSettings();

    await chrome.runtime.sendMessage({
      target: 'offscreen',
      type: 'start',
      streamId,
      settings
    });

    state.running = true;
    state.tabId = tabId;
    state.status = 'connecting';
  } catch (e) {
    state.error = String(e.message || e);
    state.running = false;
    await closeOffscreen();
    throw e;
  }
  broadcast();
}

async function stop() {
  try {
    if (await hasOffscreen()) {
      await chrome.runtime.sendMessage({ target: 'offscreen', type: 'stop' });
    }
  } catch (_) { /* offscreen may already be gone */ }
  await closeOffscreen();
  state.running = false;
  state.tabId = null;
  state.status = 'idle';
  broadcast();
}

function broadcast() {
  chrome.runtime.sendMessage({ target: 'popup', type: 'state', state })
    .catch(() => {});
  chrome.action.setBadgeText({ text: state.running ? 'ON' : '' });
  chrome.action.setBadgeBackgroundColor({ color: '#7c3aed' });
}

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg.target === 'background') {
    (async () => {
      if (msg.type === 'start') {
        try {
          await start(msg.tabId);
          sendResponse({ ok: true });
        } catch (e) {
          sendResponse({ ok: false, error: String(e.message || e) });
        }
      } else if (msg.type === 'stop') {
        await stop();
        sendResponse({ ok: true });
      } else if (msg.type === 'getState') {
        sendResponse({ ok: true, state });
      } else if (msg.type === 'status') {
        state.status = msg.status;
        if (msg.line) state.lastLine = msg.line;
        if (msg.error !== undefined) state.error = msg.error;
        broadcast();
        sendResponse({ ok: true });
      } else if (msg.type === 'settingsChanged') {
        const s = await getSettings();
        chrome.runtime.sendMessage({
          target: 'offscreen', type: 'settings', settings: s
        }).catch(() => {});
        sendResponse({ ok: true });
      }
    })();
    return true; // async response
  }
});

// If the dubbed tab goes away, shut everything down.
chrome.tabs.onRemoved.addListener((tabId) => {
  if (state.running && state.tabId === tabId) stop();
});
