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

const FIELDS = [
  'serverUrl', 'lmstudioUrl', 'lmstudioModel', 'targetLang', 'sourceLang',
  'translator',
  'voiceName', 'neuralVoices', 'autoGender', 'voiceFemale', 'voiceMale',
  'voiceSpeed', 'genderMaleMax', 'genderFemaleMin',
  'rate', 'duckVolume', 'minSegment', 'maxSegment',
  'silenceMs', 'threshold'
];

const $ = id => document.getElementById(id);

async function loadSettings() {
  const s = await chrome.storage.local.get(DEFAULTS);
  for (const f of FIELDS) {
    if ($(f) && s[f] !== undefined) $(f).value = s[f];
  }

  // If the LM Studio details were never filled in, open Settings so it isn't
  // possible to hit Start against the placeholder values.
  if (s.lmstudioModel === DEFAULTS.lmstudioModel) {
    $('settings').open = true;
    $('lmstudioModel').style.borderColor = '#8b5cf6';
  }
}

async function saveSettings() {
  const out = {};
  for (const f of FIELDS) {
    if (!$(f)) continue;
    const el = $(f);
    out[f] = el.type === 'number' ? Number(el.value) : el.value;
  }
  await chrome.storage.local.set(out);
  await chrome.runtime.sendMessage({ target: 'background', type: 'settingsChanged' });

  const btn = $('save');
  btn.textContent = 'Saved';
  setTimeout(() => { btn.textContent = 'Save settings'; }, 1200);
}

function fillVoices() {
  const sel = $('voiceName');
  const current = sel.value;
  const voices = speechSynthesis.getVoices();
  sel.innerHTML = '<option value="">Default</option>';
  for (const v of voices) {
    const o = document.createElement('option');
    o.value = v.name;
    o.textContent = `${v.name} (${v.lang})`;
    sel.appendChild(o);
  }
  sel.value = current;
}

function render(state) {
  const dot = $('dot');
  const box = $('status');
  const label = $('statusLabel');
  const line = $('statusLine');
  const btn = $('toggle');

  dot.className = 'dot' + (state.error ? ' err' : state.running ? ' on' : '');
  box.className = 'status' + (state.error ? ' err' : '');

  const labels = {
    idle: 'Idle',
    connecting: 'Connecting to local server...',
    'warming up': 'Loading Whisper model...',
    listening: 'Listening',
    dubbing: 'Dubbing',
    reconnecting: 'Reconnecting...',
    error: 'Problem'
  };
  label.textContent = labels[state.status] || state.status;
  line.textContent = state.error || state.lastLine || '';

  btn.textContent = state.running ? 'Stop dubbing' : 'Start dubbing this tab';
  btn.className = 'main' + (state.running ? ' stop' : '');
}

async function refresh() {
  const res = await chrome.runtime.sendMessage({
    target: 'background', type: 'getState'
  });
  if (res && res.state) render(res.state);
}

$('toggle').addEventListener('click', async () => {
  const res = await chrome.runtime.sendMessage({
    target: 'background', type: 'getState'
  });
  const running = res && res.state && res.state.running;

  if (running) {
    await chrome.runtime.sendMessage({ target: 'background', type: 'stop' });
  } else {
    await saveSettings();
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (!tab) return;
    if (/^(chrome|edge|about|chrome-extension):/.test(tab.url || '')) {
      render({ running: false, status: 'error',
        error: 'Open a normal web page with a video first.' });
      return;
    }
    const r = await chrome.runtime.sendMessage({
      target: 'background', type: 'start', tabId: tab.id
    });
    if (r && !r.ok) {
      render({ running: false, status: 'error', error: r.error });
      return;
    }
  }
  refresh();
});

$('save').addEventListener('click', saveSettings);

// ---- latency presets -----------------------------------------------------
// Shorter segments reach your ears sooner but cut sentences into smaller
// pieces, which the translator has less context for.
const PRESETS = {
  fast:     { minSegment: 0.8, maxSegment: 4.0, silenceMs: 320, maxQueue: 1,
              voiceSpeed: 1.1 },
  balanced: { minSegment: 1.2, maxSegment: 7.0, silenceMs: 450, maxQueue: 2,
              voiceSpeed: 1.0 },
  accurate: { minSegment: 1.5, maxSegment: 10.0, silenceMs: 700, maxQueue: 3,
              voiceSpeed: 1.0 }
};

function markPreset() {
  const cur = {
    minSegment: Number($('minSegment').value),
    maxSegment: Number($('maxSegment').value),
    silenceMs: Number($('silenceMs').value)
  };
  for (const btn of document.querySelectorAll('.presets button')) {
    const p = PRESETS[btn.dataset.preset];
    btn.classList.toggle('active',
      p.minSegment === cur.minSegment &&
      p.maxSegment === cur.maxSegment &&
      p.silenceMs === cur.silenceMs);
  }
}

for (const btn of document.querySelectorAll('.presets button')) {
  btn.addEventListener('click', async () => {
    const p = PRESETS[btn.dataset.preset];
    $('minSegment').value = p.minSegment;
    $('maxSegment').value = p.maxSegment;
    $('silenceMs').value = p.silenceMs;
    $('voiceSpeed').value = p.voiceSpeed;
    await chrome.storage.local.set({ maxQueue: p.maxQueue });
    await saveSettings();
    markPreset();
  });
}

chrome.runtime.onMessage.addListener((msg) => {
  if (msg.target === 'popup' && msg.type === 'state') render(msg.state);
});

speechSynthesis.onvoiceschanged = fillVoices;
fillVoices();
loadSettings().then(() => { fillVoices(); markPreset(); });
refresh();
setInterval(refresh, 1000);
