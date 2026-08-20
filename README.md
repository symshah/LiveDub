# LiveDub

Real-time dubbing for any video in your browser, running entirely on your own PC.
No sign-in, no credits, no cloud.

Audio from the tab → **Whisper** (local speech recognition) → **your LM Studio model**
(translation) → spoken aloud with a Windows voice, while the original soundtrack
quietly ducks underneath.

Works on YouTube, Dailymotion, Vimeo, streaming sites, and local video files opened
in the browser — anything that plays audio in a tab.

---

## This repo is open to help fix bugs

LiveDub is a working desktop app, but it has rough edges — real-world video has
endless audio corner cases, and the voice/speaker split and speech-gating can always
get smarter. This source is published so you can **debug what's wrong and send a
fix**, not just run it.

- Found a bug? Open an [issue](https://github.com/symshah/LiveDub/issues).
- Want to fix one? **Clone it, reproduce it, then open a pull request.**
- See **How it's put together** at the bottom before diving in.

Expect rough edges: this is a real app someone built by hand, not a polished SDK.

<i>The models are downloaded once during setup (about 1.5 GB) and stay on your
machine. LiveDub does not use any cloud service.</i>

---

## What you need

| | |
|---|---|
| Windows + Brave, Chrome, or Edge | you already have this |
| Python 3.10 or newer | https://www.python.org/downloads/ (tick **Add python.exe to PATH**) |

That's it. LM Studio is **optional** — see below.

A GPU helps but is not required. On CPU, the `small` Whisper model keeps up with
normal dialogue.

### Two ways to translate

**Built-in (default, recommended).** Run `install_translator.bat` once. This
installs NLLB-200, a model built specifically for translation. It's about 20×
smaller than a general LLM, roughly 10× faster, needs no other software, and
translates at least as well on subtitle-length dialogue.

**LM Studio.** Use your own LLM instead. Slower and needs LM Studio running, but
it sees the previous few lines, so it keeps names and tone more consistent across
a conversation. Switch to it under Settings → **Translator**.

Both work; the built-in one is the reason setup is now three steps instead of six.

---

## Setup (once)

**Double-click `setup.bat`.**

It installs everything, downloads all three models (speech, translation,
voices), puts a **LiveDub** shortcut on your Desktop, and opens the extensions
page with the folder path already on your clipboard.

Takes 10–20 minutes and about 2 GB, once.

The last step has to be done by hand — browsers block extensions from being
installed automatically, which is a good thing. Three clicks:

1. Turn on **Developer mode** (top right)
2. Click **Load unpacked** (top left)
3. Press **Ctrl+V** in the folder box, then Enter

Then pin the LiveDub icon to your toolbar.

---

## Watching something

1. Double-click **LiveDub** on your Desktop. Leave the window open.
2. Play your video.
3. Click the **LiveDub** icon → **Settings** → set **Spoken language of the
   video** (picking the real language beats auto-detect).
4. Click **Start dubbing this tab**. Use **F11** for fullscreen.

First line takes a few seconds while the models warm up. After that it runs
continuously, a sentence or two behind the picture.

Click **Stop dubbing** when done.

### The other scripts

| Script | What it's for |
|---|---|
| `setup.bat` | one-time install of everything |
| `start_livedub.bat` | what the Desktop shortcut runs |
| `stop_server.bat` | kills a server left running invisibly |
| `check_setup.bat` | tests an LM Studio connection |
| `install_translator.bat` / `install_voices.bat` | re-run a single component |

---

## Natural voices (optional but worth it)

The built-in Windows voices sound robotic. Run `install_voices.bat` once to
install **Kokoro**, a small neural speech model that sounds close to human.
It downloads about 340 MB, then runs entirely offline like everything else.

The installer saves `server/models/voice_sample.wav` — play it to hear what
the dub will sound like before committing.

**Male and female voices switch automatically.** The server measures the pitch
of each line of original dialogue and picks a matching voice, so male and
female characters don't all sound like the same narrator. It's right most of
the time; children, whispering, and shouting can fool it.

Pick which voices to use in the popup's Settings — eight female and eight male
options, US and UK. Set **Switch voice by speaker** to Off if you'd rather have
one consistent narrator.

If you skip this, LiveDub still works and will use Windows voices, matching
male/female where your installed voices allow it.

---

## Tuning

All in the popup's Settings panel.

**Dub lags too far behind the picture**
Lower **Max line** to 4–5 seconds, and raise **Speed** to 1.3. In `run_server.bat`,
switch `LIVEDUB_WHISPER_MODEL` to `base` for a big speed win.

**It invents lines during music or action scenes**
Raise **Mic gate** (try 0.02, then 0.03).

**It misses quiet dialogue**
Lower **Mic gate** to 0.006.

**Sentences get chopped mid-thought**
Raise **Pause split** to 600–700 ms and **Max line** to 9.

**Can't hear the dub over the movie**
Lower **Original volume** to 0.08.

**Male/female split is off for this film**
Settings → **Male below (Hz)** and **Female above (Hz)**, defaults 155 and 190.
Below the first is the male voice, above the second is the female voice, and
anything between is treated as unclear and keeps whoever spoke last. Widen the
gap for fewer wrong switches, narrow it for more responsive switching. Watch the
server log — it prints the measured pitch of every line:

```
[M] 118Hz am_adam    | ...
[F] 213Hz af_bella   | ...
```

**Player's fullscreen button doesn't work while dubbing**
Press F11 for browser fullscreen instead, or go fullscreen before pressing
Start. Tab audio capture interferes with the page's own fullscreen request.

**Wrong gender voice on a character**
Expected occasionally. Whispering, shouting, children and singing all shift
pitch. If it's consistently wrong, the speech may be too quiet to measure —
lower **Mic gate**.

**Voices still sound robotic after install_voices.bat**
Check the server window says "Using Kokoro neural voices." If it says to run
install_voices.bat, the model files didn't download. Re-run it.

**Translation quality is poor**
Use a bigger LM Studio model. An 8B instruct model is meaningfully better than a 4B
for idiomatic dialogue. Qwen and Gemma instruct models handle translation well.

**Transcription quality is poor**
In `run_server.bat`, change `LIVEDUB_WHISPER_MODEL` to `medium`. Only practical
with an NVIDIA GPU — also set `LIVEDUB_WHISPER_DEVICE=cuda`.

---

## If something doesn't work

**"Cannot reach the LiveDub server"**
`run_server.bat` isn't running, or it crashed. Check that window for a red error.

**"LM Studio: ..." error in the popup**
LM Studio's server isn't running, or the model name doesn't match. Open
http://127.0.0.1:1234/v1/models in a browser tab — it should list your model.
Copy the `id` exactly into the popup.

**Nothing is spoken but the server window shows translations**
Windows has no voices installed for the target language. Settings → Time & language
→ Speech → Manage voices → add English.

**The video goes silent when dubbing starts**
That's the capture handing audio back through the extension; it should return
immediately. If it stays silent, stop and restart dubbing.

**Extension won't load**
Make sure you selected the `extension` folder itself, not `LiveDub`.

---

## How it's put together

```
extension/
  manifest.json        permissions and wiring
  background.js        on/off state, grabs the tab audio stream
  offscreen.js         the engine: capture, ducking, VAD, websocket, speech
  capture-worklet.js   pulls raw samples off the audio graph
  popup.html/.js       controls and settings

server/
  dub_server.py        Whisper transcription + LM Studio translation over websocket
  requirements.txt
```

The extension splits audio into utterances by detecting pauses, so the model
translates whole thoughts rather than fragments. Segments are dropped rather than
queued if the machine falls behind, which keeps the dub near the picture instead of
drifting further behind as the movie goes on.

Nothing leaves your computer.
