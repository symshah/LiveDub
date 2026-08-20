// LiveDub engine.
//
// Tab audio  ->  passthrough (so you still hear the movie, ducked while dubbing)
//            ->  worklet -> downsample to 16k -> speech detection
//            ->  websocket to local server (Whisper + LM Studio)
//            ->  spoken English via the browser's own voices.

const TARGET_RATE = 16000;

let settings = null;
let stream = null;
let audioCtx = null;
let sourceNode = null;
let passthroughGain = null;
let workletNode = null;
let ws = null;

let seq = 0;
let running = false;

// ---- speech segmentation state -------------------------------------------
let speechBuf = [];        // Float32Array chunks at 16k, current utterance
let speechSamples = 0;
let silenceSamples = 0;
let inSpeech = false;
let noiseFloor = 0.005;
let preRoll = [];          // keeps the moment just before speech starts
let preRollSamples = 0;

// ---- resampler state -----------------------------------------------------
let resamplePos = 0;
let resampleTail = 0;

function log(...a) { console.log('[LiveDub]', ...a); }

function report(status, extra = {}) {
  chrome.runtime.sendMessage({
    target: 'background', type: 'status', status, ...extra
  }).catch(() => {});
}

// --------------------------------------------------------------------------
// Start / stop
// --------------------------------------------------------------------------
async function start(streamId, cfg) {
  settings = cfg;
  running = true;
  resetSegmentState();

  stream = await navigator.mediaDevices.getUserMedia({
    audio: {
      mandatory: {
        chromeMediaSource: 'tab',
        chromeMediaSourceId: streamId
      }
    },
    video: false
  });

  audioCtx = new AudioContext();
  sourceNode = audioCtx.createMediaStreamSource(stream);

  // Critical: tabCapture silences the tab, so we must play the audio back
  // ourselves. This gain node is also what we duck while the dub speaks.
  passthroughGain = audioCtx.createGain();
  passthroughGain.gain.value = 1.0;
  sourceNode.connect(passthroughGain);
  passthroughGain.connect(audioCtx.destination);

  await audioCtx.audioWorklet.addModule(
    chrome.runtime.getURL('capture-worklet.js')
  );
  workletNode = new AudioWorkletNode(audioCtx, 'capture-processor');
  workletNode.port.onmessage = (e) => onAudioChunk(e.data);

  // Tap the audio BEFORE the ducking gain, so lowering the movie volume
  // never starves the transcriber.
  sourceNode.connect(workletNode);

  // Worklets need a sink to keep pumping in some Chrome builds.
  const mute = audioCtx.createGain();
  mute.gain.value = 0;
  workletNode.connect(mute);
  mute.connect(audioCtx.destination);

  connectSocket();

  // If the user stops sharing / closes the tab.
  stream.getAudioTracks().forEach(t => {
    t.onended = () => stop();
  });
}

function stop() {
  running = false;
  try { if (ws) { ws.onclose = null; ws.close(); } } catch (_) {}
  ws = null;
  try { if (workletNode) workletNode.port.onmessage = null; } catch (_) {}
  try { if (stream) stream.getTracks().forEach(t => t.stop()); } catch (_) {}
  try { if (audioCtx) audioCtx.close(); } catch (_) {}
  stream = null; audioCtx = null; workletNode = null;
  cancelSpeech();
  resetSegmentState();
  report('idle');
}

function resetSegmentState() {
  speechBuf = []; speechSamples = 0; silenceSamples = 0;
  inSpeech = false; preRoll = []; preRollSamples = 0;
  resamplePos = 0; resampleTail = 0; noiseFloor = 0.005;
}

// --------------------------------------------------------------------------
// Websocket to the local server
// --------------------------------------------------------------------------
let reconnectTimer = null;

function connectSocket() {
  report('connecting');
  ws = new WebSocket(settings.serverUrl);
  ws.binaryType = 'arraybuffer';

  ws.onopen = () => {
    log('connected to server');
    ws.send(JSON.stringify({
      type: 'config',
      lmstudio_url: settings.lmstudioUrl,
      lmstudio_model: settings.lmstudioModel,
      target_lang: settings.targetLang,
      source_lang: settings.sourceLang,
      translate: true,
      translator: settings.translator || 'builtin',
      // These arrive from a <select> as the strings "true"/"false", so a
      // plain !== false check would leave them permanently on.
      neural_voices: settings.neuralVoices !== 'false' && settings.neuralVoices !== false,
      auto_gender: settings.autoGender !== 'false' && settings.autoGender !== false,
      voice_female: settings.voiceFemale || 'af_heart',
      voice_male: settings.voiceMale || 'am_michael',
      voice_speed: Number(settings.voiceSpeed) || 1.0,
      gender_male_max: Number(settings.genderMaleMax) || 155,
      gender_female_min: Number(settings.genderFemaleMin) || 190
    }));
    report('warming up');
  };

  ws.onmessage = (e) => {
    // A dub carrying neural speech arrives as JSON followed immediately by
    // the WAV as a binary frame.
    if (e.data instanceof ArrayBuffer) {
      if (pendingDub) {
        const dub = pendingDub;
        pendingDub = null;
        enqueue({ ...dub, wav: e.data });
      }
      return;
    }

    let msg;
    try { msg = JSON.parse(e.data); } catch (_) { return; }

    if (msg.type === 'ready') {
      report('listening');
    } else if (msg.type === 'info') {
      report('listening', { line: msg.message, error: '' });
    } else if (msg.type === 'dub') {
      if (msg.audio) {
        pendingDub = msg;          // WAV is the next frame
      } else {
        enqueue(msg);              // fall back to a Windows voice
      }
      const who = msg.gender && msg.gender !== 'unknown'
        ? `${msg.gender === 'female' ? '♀' : '♂'} ` : '';
      report('dubbing', { line: who + msg.text });
    } else if (msg.type === 'error') {
      log('server error:', msg.message);
      report('error', { error: msg.message });
    }
  };

  ws.onerror = () => {
    report('error', {
      error: 'Cannot reach the LiveDub server. Is run_server.bat open?'
    });
  };

  ws.onclose = () => {
    if (!running) return;
    report('reconnecting');
    clearTimeout(reconnectTimer);
    reconnectTimer = setTimeout(() => { if (running) connectSocket(); }, 2000);
  };
}

// --------------------------------------------------------------------------
// Audio chunk -> downsample -> voice activity detection
// --------------------------------------------------------------------------
function onAudioChunk(chunk) {
  if (!running) return;

  const down = downsample(chunk, audioCtx.sampleRate, TARGET_RATE);
  if (down.length === 0) return;

  const rms = Math.sqrt(down.reduce((a, v) => a + v * v, 0) / down.length);

  // Track a slow noise floor so quiet scenes and loud scenes both work.
  if (!inSpeech) {
    noiseFloor = noiseFloor * 0.97 + rms * 0.03;
  }
  const gate = Math.max(settings.threshold, noiseFloor * 2.2);
  const isSpeech = rms > gate;

  if (!inSpeech) {
    // Keep ~300ms of lead-in so we don't clip the first syllable.
    preRoll.push(down);
    preRollSamples += down.length;
    while (preRollSamples > TARGET_RATE * 0.3) {
      preRollSamples -= preRoll.shift().length;
    }

    if (isSpeech) {
      inSpeech = true;
      speechBuf = preRoll.slice();
      speechSamples = preRollSamples;
      preRoll = []; preRollSamples = 0;
      silenceSamples = 0;
    }
    return;
  }

  speechBuf.push(down);
  speechSamples += down.length;
  silenceSamples = isSpeech ? 0 : silenceSamples + down.length;

  const silenceLimit = TARGET_RATE * (settings.silenceMs / 1000);
  const minLen = TARGET_RATE * settings.minSegment;
  const maxLen = TARGET_RATE * settings.maxSegment;

  if (speechSamples >= maxLen) {
    flush();
  } else if (silenceSamples >= silenceLimit) {
    if (speechSamples - silenceSamples >= minLen * 0.5 && speechSamples >= minLen) {
      flush();
    } else {
      // Too short to be a real line - discard and go back to listening.
      inSpeech = false;
      speechBuf = []; speechSamples = 0; silenceSamples = 0;
    }
  }
}

function flush() {
  const total = speechSamples;
  const out = new Float32Array(total);
  let o = 0;
  for (const c of speechBuf) { out.set(c, o); o += c.length; }

  speechBuf = []; speechSamples = 0; silenceSamples = 0; inSpeech = false;

  if (!ws || ws.readyState !== WebSocket.OPEN) return;
  if (total < TARGET_RATE * 0.5) return;

  seq++;
  ws.send(JSON.stringify({ type: 'segment', seq, samples: total }));
  ws.send(out.buffer);
}

// Chrome usually runs the graph at 44.1k or 48k; Whisper wants exactly 16k.
// `resamplePos` carries the fractional position across chunk boundaries and
// `resampleTail` remembers the last sample, so the seam between two worklet
// chunks interpolates cleanly instead of clicking.
function downsample(input, fromRate, toRate) {
  if (fromRate === toRate) return Float32Array.from(input);

  const n = input.length;
  if (n === 0) return new Float32Array(0);

  const ratio = fromRate / toRate;
  let pos = resamplePos;             // >= -1
  const outLen = Math.floor((n - 1 - pos) / ratio) + 1;

  if (outLen <= 0) {
    resamplePos = pos - n;
    resampleTail = input[n - 1];
    return new Float32Array(0);
  }

  const out = new Float32Array(outLen);
  for (let i = 0; i < outLen; i++) {
    const idx = Math.floor(pos);
    const frac = pos - idx;
    const a = idx < 0 ? resampleTail : input[idx];
    const b = input[idx + 1 < 0 ? 0 : Math.min(idx + 1, n - 1)];
    out[i] = a + (b - a) * frac;
    pos += ratio;
  }

  resampleTail = input[n - 1];
  resamplePos = pos - n;
  return out;
}

// --------------------------------------------------------------------------
// Speaking (browser voices) + ducking the original audio
// --------------------------------------------------------------------------
const speakQueue = [];
let speaking = false;
let pendingDub = null;
let currentAudio = null;

function enqueue(item) {
  if (!item || !item.text) return;
  speakQueue.push(item);

  // If we've fallen behind the picture, skip ahead rather than drift.
  while (speakQueue.length > (settings.maxQueue || 2)) {
    const dropped = speakQueue.shift();
    if (dropped && dropped.url) URL.revokeObjectURL(dropped.url);
    log('dropped a line to stay in sync');
  }
  pump();
}

function pump() {
  if (speaking || speakQueue.length === 0) return;
  const item = speakQueue.shift();
  speaking = true;
  duck(true);

  const done = () => {
    speaking = false;
    currentAudio = null;
    if (speakQueue.length === 0) duck(false);
    setTimeout(pump, 40);
  };

  if (item.wav) {
    playWav(item, done);
  } else {
    speakWithBrowserVoice(item, done);
  }
}

// ---- Kokoro neural speech ------------------------------------------------
function playWav(item, done) {
  let url;
  try {
    url = URL.createObjectURL(new Blob([item.wav], { type: 'audio/wav' }));
  } catch (e) {
    log('blob failed', e);
    return speakWithBrowserVoice(item, done);
  }

  const a = new Audio(url);
  a.volume = Number(settings.volume) || 1.0;
  currentAudio = a;

  const finish = () => { URL.revokeObjectURL(url); done(); };
  a.onended = finish;
  a.onerror = () => {
    URL.revokeObjectURL(url);
    log('wav playback failed, using a browser voice');
    speakWithBrowserVoice(item, done);
  };

  a.play().catch(e => {
    URL.revokeObjectURL(url);
    log('play() rejected', e);
    speakWithBrowserVoice(item, done);
  });
}

// ---- Fallback: Windows voices, matched to the speaker --------------------
function pickVoice(gender) {
  const voices = speechSynthesis.getVoices();
  if (!voices.length) return null;

  if (settings.voiceName) {
    const v = voices.find(v => v.name === settings.voiceName);
    if (v) return v;
  }

  const en = voices.filter(v => v.lang.toLowerCase().startsWith('en'));
  const pool = en.length ? en : voices;

  // Windows voice names are the only gender hint available.
  const FEMALE = /zira|aria|jenny|hazel|susan|linda|heera|eva|female|samantha|catherine|michelle|sonia/i;
  const MALE = /david|mark|george|guy|ryan|james|richard|male|daniel|alex|william|christopher/i;

  if (gender === 'female') {
    const f = pool.find(v => FEMALE.test(v.name));
    if (f) return f;
  } else if (gender === 'male') {
    const m = pool.find(v => MALE.test(v.name));
    if (m) return m;
  }
  return pool[0];
}

function speakWithBrowserVoice(item, done) {
  const u = new SpeechSynthesisUtterance(item.text);
  const v = pickVoice(item.gender);
  if (v) { u.voice = v; u.lang = v.lang; }
  u.rate = Number(settings.rate) || 1.15;
  u.volume = Number(settings.volume) || 1.0;

  // Nudge the pitch to reinforce the speaker's gender when we only have
  // one usable voice installed.
  let pitch = Number(settings.pitch) || 1.0;
  if (v && item.gender === 'female' && !/zira|aria|jenny|hazel|female/i.test(v.name)) {
    pitch += 0.35;
  } else if (v && item.gender === 'male' && /zira|aria|jenny|hazel|female/i.test(v.name)) {
    pitch -= 0.35;
  }
  u.pitch = Math.max(0, Math.min(2, pitch));

  u.onend = done;
  u.onerror = done;

  try {
    speechSynthesis.speak(u);
  } catch (e) {
    log('tts error', e);
    done();
  }
}

function cancelSpeech() {
  for (const item of speakQueue) {
    if (item && item.url) URL.revokeObjectURL(item.url);
  }
  speakQueue.length = 0;
  speaking = false;
  pendingDub = null;
  try { if (currentAudio) { currentAudio.pause(); currentAudio = null; } } catch (_) {}
  try { speechSynthesis.cancel(); } catch (_) {}
}

let duckTimer = null;
function duck(on) {
  if (!passthroughGain || !audioCtx) return;
  clearTimeout(duckTimer);
  const target = on ? Number(settings.duckVolume) : 1.0;
  const now = audioCtx.currentTime;
  passthroughGain.gain.cancelScheduledValues(now);
  passthroughGain.gain.setTargetAtTime(target, now, 0.08);
}

// --------------------------------------------------------------------------
// Messages from the service worker
// --------------------------------------------------------------------------
chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg.target !== 'offscreen') return;

  if (msg.type === 'start') {
    start(msg.streamId, msg.settings)
      .then(() => sendResponse({ ok: true }))
      .catch(e => {
        log('start failed', e);
        report('error', { error: String(e.message || e) });
        sendResponse({ ok: false, error: String(e.message || e) });
      });
    return true;
  }

  if (msg.type === 'stop') { stop(); sendResponse({ ok: true }); return true; }

  if (msg.type === 'settings') {
    settings = msg.settings;
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({
        type: 'config',
        lmstudio_url: settings.lmstudioUrl,
        lmstudio_model: settings.lmstudioModel,
        target_lang: settings.targetLang,
        source_lang: settings.sourceLang,
        translate: true,
      translator: settings.translator || 'builtin',
        neural_voices: settings.neuralVoices !== false,
        auto_gender: settings.autoGender !== false,
        voice_female: settings.voiceFemale || 'af_heart',
        voice_male: settings.voiceMale || 'am_michael',
        voice_speed: Number(settings.voiceSpeed) || 1.0,
      gender_male_max: Number(settings.genderMaleMax) || 155,
      gender_female_min: Number(settings.genderFemaleMin) || 190
      }));
    }
    sendResponse({ ok: true });
    return true;
  }

  if (msg.type === 'voices') {
    const voices = speechSynthesis.getVoices()
      .map(v => ({ name: v.name, lang: v.lang }));
    sendResponse({ ok: true, voices });
    return true;
  }
});

// Chrome loads voices asynchronously.
speechSynthesis.getVoices();
speechSynthesis.onvoiceschanged = () => speechSynthesis.getVoices();
