"""
LiveDub local server
====================
Receives raw audio from the browser extension, transcribes it with
faster-whisper, translates it with your local LM Studio model, and sends
the English text back to be spoken aloud.

Everything runs on your machine. No accounts, no cloud, no cost.

Run:  python dub_server.py
"""

import asyncio
import json
import logging
import os
import re
import sys
import time
from typing import Optional

import numpy as np
import httpx
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

import speaker
import translator
import tts

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-7s %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("livedub")

# --------------------------------------------------------------------------
# Configuration (override with environment variables)
# --------------------------------------------------------------------------
HOST = os.environ.get("LIVEDUB_HOST", "127.0.0.1")
PORT = int(os.environ.get("LIVEDUB_PORT", "8765"))

# Whisper model size. tiny / base / small / medium / large-v3
# "small" is the sweet spot for real-time on CPU. Use "medium" if you have a GPU.
WHISPER_MODEL = os.environ.get("LIVEDUB_WHISPER_MODEL", "small")
WHISPER_DEVICE = os.environ.get("LIVEDUB_WHISPER_DEVICE", "auto")   # auto/cpu/cuda
WHISPER_COMPUTE = os.environ.get("LIVEDUB_WHISPER_COMPUTE", "")     # int8 / float16 / ...

SAMPLE_RATE = 16000

# --------------------------------------------------------------------------
# Whisper
# --------------------------------------------------------------------------
_model = None


def load_model():
    global _model
    if _model is not None:
        return _model

    from faster_whisper import WhisperModel

    device = WHISPER_DEVICE
    compute = WHISPER_COMPUTE

    if device == "auto":
        device = "cpu"
        try:
            import ctranslate2

            if ctranslate2.get_cuda_device_count() > 0:
                device = "cuda"
        except Exception:
            pass

    if not compute:
        compute = "float16" if device == "cuda" else "int8"

    log.info("Loading Whisper '%s' on %s (%s) ...", WHISPER_MODEL, device, compute)
    log.info("First run downloads the model - this can take a few minutes.")
    _model = WhisperModel(WHISPER_MODEL, device=device, compute_type=compute)
    log.info("Whisper ready.")
    return _model


def transcribe(audio: np.ndarray, source_lang: Optional[str]) -> tuple[str, str]:
    """Returns (text, detected_language)."""
    model = load_model()
    segments, info = model.transcribe(
        audio,
        language=source_lang if source_lang and source_lang != "auto" else None,
        task="transcribe",
        beam_size=1,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 300},
        condition_on_previous_text=False,
        no_speech_threshold=0.5,
    )
    text = " ".join(s.text.strip() for s in segments).strip()
    return text, getattr(info, "language", "") or ""


# --------------------------------------------------------------------------
# LM Studio translation
# --------------------------------------------------------------------------
SYSTEM_PROMPT = (
    "You are a live subtitle translator for a movie. "
    "Translate the user's line into natural, spoken {target}. "
    "Rules: output ONLY the translation, nothing else. "
    "No quotes, no notes, no explanations, no speaker labels, no romanization. "
    "Keep it short and conversational, like real dialogue. "
    "If the line is already in {target}, repeat it unchanged. "
    "If the line is meaningless noise, output an empty response."
)


# --------------------------------------------------------------------------
# Finding LM Studio
#
# The port in the extension's settings is easy to get wrong, so rather than
# fail we probe the usual ones and use whichever actually answers. We also
# correct the model name to whatever is really loaded.
# --------------------------------------------------------------------------
CANDIDATE_PORTS = [1234, 8443, 8080, 1235, 8000, 5000]


async def resolve_lmstudio(client: httpx.AsyncClient, preferred: str):
    """Returns (working_base_url, [model_ids]) or (None, [])."""
    tries = []
    if preferred:
        tries.append(preferred.rstrip("/"))
    for p in CANDIDATE_PORTS:
        for host in ("127.0.0.1", "localhost"):
            u = f"http://{host}:{p}/v1"
            if u not in tries:
                tries.append(u)

    for u in tries:
        try:
            r = await client.get(u + "/models", timeout=2.5)
            if r.status_code == 200:
                ids = [m.get("id") for m in r.json().get("data", []) if m.get("id")]
                if ids:
                    return u, ids
        except Exception:
            continue
    return None, []


# Flipped automatically the first time a model refuses a system message.
_no_system_role = False
# Flipped if the server rejects the "stop thinking" parameters.
_no_reasoning_args = False


# --------------------------------------------------------------------------
# Cleaning up reasoning-model output
#
# Models like Gemma 4, Qwen3 and gpt-oss "think out loud" before answering.
# For live dubbing that is fatal: the thinking eats the token budget, adds
# seconds of delay, and would be read aloud as gibberish. We ask the server
# to turn thinking off, and scrub anything that leaks through anyway.
# --------------------------------------------------------------------------
_THOUGHT_OPEN = re.compile(
    r"<\|?\s*(channel|think|thought|reasoning|analysis)\b[^>]*\|?>", re.I)
_ANY_TAG = re.compile(r"<\|[^>]{0,40}\|?>|<\/?\|?(channel|think|thought|reasoning"
                      r"|analysis|message|final|start|end)\|?>", re.I)
_LABEL = re.compile(r"^\s*(final|translation|output|answer|english)\s*:\s*", re.I)
_QUOTED = re.compile(r"[\"“”']([^\"“”'\n]{4,300})[\"“”']")


def looks_like_reasoning(s: str) -> bool:
    """True if the text is the model's scratchpad rather than a subtitle."""
    if _THOUGHT_OPEN.search(s) or "<|" in s:
        return True
    if re.search(r"^\s*[\*\-•]\s+", s, re.M):        # bullet list
        return True
    if re.search(r"\b(Source|Context|Meaning|Literal|Natural|Nuance)\s*:", s):
        return True
    if s.count("\n") >= 2:
        return True
    return False


def recover_translation(s: str) -> str:
    """
    Last resort: pull a usable subtitle out of a leaked scratchpad.
    Reasoning models list candidate translations in quotes, so the last
    complete quoted sentence is usually the one they settled on.
    """
    candidates = [m.group(1).strip() for m in _QUOTED.finditer(s)]
    # Drop the model quoting the source line back at itself.
    candidates = [c for c in candidates if len(c.split()) >= 3]
    if candidates:
        return candidates[-1]

    # Otherwise take the last plain, non-bullet line that reads like a sentence.
    for line in reversed([l.strip() for l in s.splitlines() if l.strip()]):
        if re.match(r"^[\*\-•#]", line):
            continue
        if re.search(r"\b(Source|Context|Meaning|Literal|Natural)\s*:", line):
            continue
        if len(line.split()) >= 3:
            return line
    return ""


def clean_output(raw: str) -> str:
    s = (raw or "").strip()
    if not s:
        return ""

    # If a completed thought block is present, keep only what comes after it.
    for marker in ("</think>", "</thought>", "</reasoning>", "</analysis>",
                   "<|message|>", "<|final|>"):
        if marker in s:
            s = s.split(marker)[-1]

    leaked = looks_like_reasoning(s)
    if leaked:
        s = recover_translation(s) or s

    s = _ANY_TAG.sub(" ", s)
    s = re.sub(r"\s+", " ", s).strip()
    s = _LABEL.sub("", s).strip()
    s = s.strip('"').strip("'").strip("“”").strip()

    # If it still looks like a scratchpad, better to say nothing than to
    # read analysis aloud over the movie.
    if looks_like_reasoning(s):
        return ""
    return s


async def translate(
    client: httpx.AsyncClient,
    base_url: str,
    model: str,
    text: str,
    target: str,
    context: list[str],
) -> str:
    system = SYSTEM_PROMPT.format(target=target)

    def build(use_system: bool):
        msgs = []
        if use_system:
            msgs.append({"role": "system", "content": system})

        # A little rolling context helps the model keep names and tone consistent.
        for prev in context[-3:]:
            msgs.append({"role": "user", "content": prev["src"]})
            msgs.append({"role": "assistant", "content": prev["dst"]})

        if use_system:
            msgs.append({"role": "user", "content": text})
        else:
            # Gemma and a few other templates reject a system role outright,
            # so fold the instructions into the first user turn instead.
            if len(msgs) == 0:
                msgs.append({"role": "user",
                             "content": f"{system}\n\nLine to translate:\n{text}"})
            else:
                msgs.insert(0, {"role": "user", "content": system})
                msgs.insert(1, {"role": "assistant", "content": "Understood."})
                msgs.append({"role": "user", "content": text})
        return msgs

    url = base_url.rstrip("/") + "/chat/completions"

    async def call(use_system: bool, no_reasoning: bool):
        payload = {
            "model": model,
            "messages": build(use_system),
            "temperature": 0.2,
            # Generous, so that if a model does think, it still has room to
            # reach the actual answer instead of being cut off mid-thought.
            "max_tokens": 512,
            "stream": False,
        }
        if no_reasoning:
            # Different servers spell this differently; sending all three is
            # harmless and covers LM Studio, llama.cpp and vLLM.
            payload["reasoning_effort"] = "none"
            payload["chat_template_kwargs"] = {"enable_thinking": False}
            payload["enable_thinking"] = False

        r = await client.post(url, json=payload, timeout=90.0)
        r.raise_for_status()
        return r.json()

    global _no_system_role, _no_reasoning_args

    # Peel off unsupported features one at a time until the call goes through.
    # Whatever we learn sticks for the rest of the session, so this costs a
    # couple of retries once and nothing thereafter.
    data = None
    for _ in range(4):
        try:
            data = await call(not _no_system_role, not _no_reasoning_args)
            break
        except httpx.HTTPStatusError as e:
            body = ""
            try:
                body = e.response.text.lower()
            except Exception:
                pass

            if not _no_reasoning_args and (
                "reasoning" in body or "thinking" in body or "chat_template" in body
                or "unknown" in body or "unexpected" in body
            ):
                log.warning("Server rejected the no-thinking options - dropping them.")
                _no_reasoning_args = True
                continue
            if not _no_system_role and "system" in body and "role" in body:
                log.warning("Model rejects the system role - switching to inline "
                            "instructions (normal for Gemma).")
                _no_system_role = True
                continue
            raise

    if data is None:
        raise RuntimeError("LM Studio rejected every request variant.")

    choice = data["choices"][0]
    msg = choice.get("message", {}) or {}
    raw = (msg.get("content") or "").strip()

    # Some builds return the thinking separately and leave content empty.
    if not raw:
        raw = (msg.get("reasoning_content") or msg.get("reasoning") or "").strip()

    truncated = choice.get("finish_reason") == "length"
    out = clean_output(raw)

    if not out and truncated:
        log.warning("Model ran out of tokens while thinking - skipping this line. "
                    "Turn reasoning off in LM Studio for much better speed.")
    return out


# --------------------------------------------------------------------------
# App
# --------------------------------------------------------------------------
app = FastAPI(title="LiveDub")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
async def health():
    return {
        "ok": True,
        "whisper_model": WHISPER_MODEL,
        "loaded": _model is not None,
    }


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    log.info("Extension connected.")

    cfg = {
        "lmstudio_url": "http://127.0.0.1:1234/v1",
        "lmstudio_model": "local-model",
        "target_lang": "English",
        "source_lang": "auto",
        "translate": True,
        # "builtin" = NLLB running here; "lmstudio" = an external LLM.
        "translator": "builtin",
        "neural_voices": True,
        "voice_female": tts.DEFAULT_FEMALE,
        "voice_male": tts.DEFAULT_MALE,
        "voice_speed": 1.0,
        "auto_gender": True,
        "gender_male_max": speaker.DEFAULT_MALE_MAX,
        "gender_female_min": speaker.DEFAULT_FEMALE_MIN,
    }
    context: list[dict] = []
    queue: asyncio.Queue = asyncio.Queue()
    pending_meta: dict = {}
    # Warn about a given problem once per session, not once per line.
    nagged = {"tts": False, "mt": False}
    # Last confidently-identified speaker, used when a line is unmeasurable.
    last_gender = {"value": "unknown"}
    voice_stats: dict = {"male": 0, "female": 0, "unknown": 0}

    # trust_env=False so a system proxy or VPN never intercepts our
    # localhost call to LM Studio.
    async with httpx.AsyncClient(trust_env=False) as client:

        # Two stages joined by a queue, so the next line is being transcribed
        # while the current one is still being translated and spoken. Each
        # stage is sequential, so lines still come out in the right order.
        mt_queue: asyncio.Queue = asyncio.Queue()

        async def asr_stage():
            """Speech -> text, plus who's speaking."""
            while True:
                item = await queue.get()
                if item is None:
                    await mt_queue.put(None)
                    queue.task_done()
                    break
                audio, seq, started = item
                try:
                    loop = asyncio.get_running_loop()

                    t0 = time.time()
                    text, lang = await loop.run_in_executor(
                        None, transcribe, audio, cfg["source_lang"]
                    )
                    t_asr = time.time() - t0

                    if not text or len(text) < 2:
                        continue

                    # Whisper hallucinates these on silence/music.
                    junk = {
                        "thank you.", "thanks for watching!", "you", ".", "...",
                        "thank you for watching.", "bye.", "subs by www.zeoranger.co.uk",
                    }
                    if text.lower().strip() in junk:
                        log.debug("skipped hallucination: %s", text)
                        continue

                    # Pitch tells us which voice to answer in. It's only a few
                    # milliseconds, and doing it here keeps the audio out of
                    # the second stage entirely.
                    gender, hz, conf = ("unknown", 0.0, 0.0)
                    if cfg["auto_gender"]:
                        gender, hz, conf = await loop.run_in_executor(
                            None, speaker.classify, audio,
                            speaker.SAMPLE_RATE,
                            float(cfg["gender_male_max"]),
                            float(cfg["gender_female_min"]))

                        # When a line is too noisy or too short to measure,
                        # stay with whoever spoke last rather than snapping
                        # back to the default voice mid-conversation.
                        if gender == "unknown":
                            gender = last_gender["value"]
                        else:
                            last_gender["value"] = gender

                    await ws.send_text(json.dumps(
                        {"type": "transcript", "seq": seq, "text": text,
                         "lang": lang}
                    ))

                    await mt_queue.put(
                        (text, lang, gender, hz, conf, seq, started, t_asr))
                except Exception:
                    log.exception("transcription error")
                finally:
                    queue.task_done()

        async def voice_stage():
            """Text -> English -> speech."""
            while True:
                item = await mt_queue.get()
                if item is None:
                    mt_queue.task_done()
                    break
                text, lang, gender, hz, conf, seq, started, t_asr = item
                try:
                    loop = asyncio.get_running_loop()
                    out = text
                    t_mt = 0.0
                    engine_used = "-"

                    # Built-in translator: no external app, ~10x faster.
                    if cfg["translate"] and cfg["translator"] == "builtin":
                        t1 = time.time()
                        out = await loop.run_in_executor(
                            None, translator.ENGINE.translate,
                            text, lang or cfg["source_lang"],
                            cfg["target_lang"])
                        t_mt = time.time() - t1
                        engine_used = "builtin"

                        if not out:
                            if not nagged["mt"]:
                                nagged["mt"] = True
                                await ws.send_text(json.dumps({
                                    "type": "error",
                                    "message": translator.ENGINE.error or
                                               "Built-in translator "
                                               "unavailable - run "
                                               "install_translator.bat"
                                }))
                            # Fall through to LM Studio rather than lose the line.
                            log.warning("Built-in translator unavailable - "
                                        "falling back to LM Studio.")
                            cfg["translator"] = "lmstudio"
                            out = text

                    if cfg["translate"] and cfg["translator"] == "lmstudio" \
                            and out == text:
                        t1 = time.time()
                        engine_used = "lmstudio"
                        try:
                            out = await translate(
                                client,
                                cfg["lmstudio_url"],
                                cfg["lmstudio_model"],
                                text,
                                cfg["target_lang"],
                                context,
                            )
                        except Exception as e:
                            # LM Studio may have been restarted on another
                            # port; look for it again before giving up.
                            recovered = False
                            if "connect" in str(e).lower():
                                found, ids = await resolve_lmstudio(
                                    client, cfg["lmstudio_url"])
                                if found:
                                    log.warning("Reconnected to LM Studio at %s",
                                                found)
                                    cfg["lmstudio_url"] = found
                                    if cfg["lmstudio_model"] not in ids:
                                        cfg["lmstudio_model"] = ids[0]
                                    try:
                                        out = await translate(
                                            client, cfg["lmstudio_url"],
                                            cfg["lmstudio_model"], text,
                                            cfg["target_lang"], context)
                                        recovered = True
                                    except Exception:
                                        pass

                            if not recovered:
                                detail = str(e)
                                if "connect" in detail.lower():
                                    detail = (
                                        "not running, or no model loaded. "
                                        "Start its server in LM Studio."
                                    )
                                log.error("LM Studio error at %s: %s",
                                          cfg["lmstudio_url"], e)
                                await ws.send_text(json.dumps(
                                    {"type": "error",
                                     "message": f"LM Studio: {detail}"}
                                ))
                                continue
                        t_mt = time.time() - t1

                    if not out:
                        continue

                    context.append({"src": text, "dst": out})
                    del context[:-6]

                    # Neural speech, if the voices are installed.
                    wav = b""
                    voice = ""
                    t_tts = 0.0
                    if cfg["neural_voices"]:
                        if not tts.ENGINE.load():
                            if not nagged["tts"]:
                                nagged["tts"] = True
                                await ws.send_text(json.dumps({
                                    "type": "error",
                                    "message": "Natural voices not installed - "
                                               "run install_voices.bat"
                                }))
                        else:
                            voice = tts.ENGINE.pick_voice(
                                gender, cfg["voice_female"], cfg["voice_male"])
                            t2 = time.time()
                            wav = await loop.run_in_executor(
                                None, tts.ENGINE.synth, out, voice,
                                cfg["voice_speed"])
                            t_tts = time.time() - t2

                            if not wav and not nagged["tts"]:
                                nagged["tts"] = True
                                await ws.send_text(json.dumps({
                                    "type": "error",
                                    "message": tts.ENGINE.error or
                                               "Natural voices failed - "
                                               "re-run install_voices.bat"
                                }))

                    voice_stats[gender if gender in voice_stats else "unknown"] += 1

                    log.info("%s %3.0fHz %-11s | %s  ->  %s   "
                             "(asr %.1f mt %.1f[%s] tts %.1f)",
                             {"male": "[M]", "female": "[F]"}.get(gender, "[?]"),
                             hz, voice or "windows",
                             text[:40], out[:40],
                             t_asr, t_mt, engine_used, t_tts)

                    # Every 20 lines, say how the speaker split is going.
                    total_lines = sum(voice_stats.values())
                    if total_lines % 20 == 0:
                        log.info("   speakers so far: %d male, %d female, "
                                 "%d unmeasurable",
                                 voice_stats["male"], voice_stats["female"],
                                 voice_stats["unknown"])

                    await ws.send_text(json.dumps({
                        "type": "dub",
                        "seq": seq,
                        "source": text,
                        "text": out,
                        "lang": lang,
                        "gender": gender,
                        "pitch": round(hz, 1),
                        "confidence": round(conf, 2),
                        "voice": voice,
                        "audio": bool(wav),
                        "latency": round(time.time() - started, 2),
                    }))

                    # The WAV follows its metadata as the next binary frame.
                    if wav:
                        await ws.send_bytes(wav)
                except Exception as e:
                    log.exception("voice stage error")
                    try:
                        await ws.send_text(json.dumps(
                            {"type": "error", "message": str(e)}))
                    except Exception:
                        pass
                finally:
                    mt_queue.task_done()

        tasks = [asyncio.create_task(asr_stage()),
                 asyncio.create_task(voice_stage())]

        try:
            while True:
                msg = await ws.receive()

                if msg.get("type") == "websocket.disconnect":
                    break

                if msg.get("text") is not None:
                    data = json.loads(msg["text"])
                    kind = data.get("type")

                    if kind == "config":
                        cfg.update({k: v for k, v in data.items() if k in cfg})

                        # Only go hunting for LM Studio if we actually need it.
                        found, ids = (None, [])
                        if cfg["translator"] == "lmstudio":
                            found, ids = await resolve_lmstudio(
                                client, cfg["lmstudio_url"])
                        else:
                            await ws.send_text(json.dumps({
                                "type": "info",
                                "message": "Built-in translator (no LM Studio)"
                            }))
                        if found:
                            if found != cfg["lmstudio_url"].rstrip("/"):
                                log.warning(
                                    "LM Studio isn't at %s - found it at %s, "
                                    "using that.", cfg["lmstudio_url"], found)
                            cfg["lmstudio_url"] = found

                            if cfg["lmstudio_model"] not in ids:
                                log.warning(
                                    "Model '%s' isn't loaded - using '%s' instead.",
                                    cfg["lmstudio_model"], ids[0])
                                cfg["lmstudio_model"] = ids[0]

                            await ws.send_text(json.dumps({
                                "type": "info",
                                "message": f"{cfg['lmstudio_model']} @ "
                                           f"{found.split('//')[-1]}"
                            }))
                        elif cfg["translator"] == "lmstudio":
                            log.error("Could not find LM Studio on any usual "
                                      "port. Is its server running with a "
                                      "model loaded?")
                            await ws.send_text(json.dumps({
                                "type": "error",
                                "message": "LM Studio not found - start its "
                                           "server, or switch Translator to "
                                           "Built-in."
                            }))

                        log.info("Config: %s / model=%s / target=%s / src=%s",
                                 cfg["lmstudio_url"], cfg["lmstudio_model"],
                                 cfg["target_lang"], cfg["source_lang"])
                        # Warm up Whisper and the voices so the first line
                        # isn't slow.
                        try:
                            loop = asyncio.get_running_loop()
                            await loop.run_in_executor(None, load_model)

                            if cfg["translator"] == "builtin":
                                ok = await loop.run_in_executor(
                                    None, translator.ENGINE.load)
                                if not ok:
                                    log.warning("%s", translator.ENGINE.error)
                                    await ws.send_text(json.dumps({
                                        "type": "error",
                                        "message": translator.ENGINE.error
                                    }))

                            if cfg["neural_voices"]:
                                ok = await loop.run_in_executor(
                                    None, tts.ENGINE.load)
                                if ok:
                                    log.info("Using Kokoro neural voices.")
                                else:
                                    await ws.send_text(json.dumps({
                                        "type": "info",
                                        "message": "Using basic Windows voices "
                                                   "- run install_voices.bat"
                                    }))

                            await ws.send_text(json.dumps({"type": "ready"}))
                        except Exception as e:
                            log.error("Whisper failed to load: %s", e)
                            await ws.send_text(json.dumps({
                                "type": "error",
                                "message": f"Whisper failed to load: {e}"
                            }))

                    elif kind == "segment":
                        pending_meta = data  # next binary frame belongs to this

                    elif kind == "reset":
                        context.clear()

                elif msg.get("bytes") is not None:
                    raw = msg["bytes"]
                    audio = np.frombuffer(raw, dtype=np.float32).copy()
                    if audio.size < SAMPLE_RATE // 2:  # < 0.5s, ignore
                        continue

                    # If we're falling behind, drop the oldest work rather than
                    # letting the dub drift minutes behind the picture.
                    while queue.qsize() >= 3:
                        try:
                            queue.get_nowait()
                            queue.task_done()
                            log.warning("Backlog - dropped a segment to catch up.")
                        except asyncio.QueueEmpty:
                            break

                    await queue.put((
                        audio,
                        pending_meta.get("seq", 0),
                        time.time(),
                    ))

        except WebSocketDisconnect:
            pass
        except Exception:
            log.exception("socket error")
        finally:
            await queue.put(None)
            for t in tasks:
                try:
                    await asyncio.wait_for(t, timeout=30)
                except Exception:
                    t.cancel()
            log.info("Extension disconnected.")


def port_in_use(host: str, port: int) -> bool:
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


def check_port_free() -> bool:
    """Returns True if we can start. Explains the problem if we can't."""
    if not port_in_use(HOST, PORT):
        return True

    # Is it us, already running in another window?
    mine = False
    try:
        r = httpx.get(f"http://{HOST}:{PORT}/health", timeout=2.0,
                      trust_env=False)
        mine = r.status_code == 200 and r.json().get("ok") is True
    except Exception:
        pass

    print()
    if mine:
        print("  A LiveDub server is ALREADY RUNNING.")
        print()
        print("  If you can see its window, just use that one.")
        print()
        print("  If you can't see any window, a previous server is still")
        print("  running invisibly - closing a console doesn't always stop")
        print("  the process behind it. Run stop_server.bat to clear it,")
        print("  then start this again.")
    else:
        print(f"  Port {PORT} is already taken by another program.")
        print()
        print("  Close whatever is using it, or set a different port with")
        print(f"  LIVEDUB_PORT in run_server.bat (and update the LiveDub")
        print("  server address in the extension's Settings to match).")
    print()
    return False


def main():
    import uvicorn

    print()
    print("  LiveDub server")
    print("  " + "-" * 44)
    print(f"  Listening on   ws://{HOST}:{PORT}/ws")
    print(f"  Whisper model  {WHISPER_MODEL}")
    print("  Keep this window open while you watch.")
    print()

    # Fail fast and clearly, before spending a minute loading Whisper.
    if not check_port_free():
        input("  Press Enter to close.")
        sys.exit(1)

    try:
        load_model()
    except Exception as e:
        log.error("Could not load Whisper: %s", e)
        log.error("Run install.bat first.")
        sys.exit(1)

    uvicorn.run(app, host=HOST, port=PORT, log_level="warning")


if __name__ == "__main__":
    main()
