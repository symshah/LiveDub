"""
Neural voices via Kokoro (ONNX).

Kokoro is a small, high quality text-to-speech model that runs locally and
sounds far more natural than the built-in Windows voices. It is optional:
if the model files aren't present, LiveDub falls back to the browser's own
voices and keeps working.

Model files go in server/models/:
    kokoro-v1.0.onnx
    voices-v1.0.bin
Run install_voices.bat to fetch them.
"""

import io
import logging
import os
import wave

import numpy as np

log = logging.getLogger("livedub.tts")

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL_DIR = os.environ.get("LIVEDUB_TTS_DIR", os.path.join(HERE, "models"))

MODEL_CANDIDATES = [
    "kokoro-v1.0.onnx",
    "kokoro-v1.0.fp16.onnx",
    "kokoro-v1.0.int8.onnx",
]
VOICES_FILE = "voices-v1.0.bin"

# Kokoro voice names. "a" prefix = American, "b" = British.
FEMALE_VOICES = [
    "af_heart", "af_bella", "af_nicole", "af_sarah", "af_sky", "af_nova",
    "af_aoede", "af_kore", "af_jessica", "af_river", "af_alloy",
    "bf_emma", "bf_isabella", "bf_alice", "bf_lily",
]
MALE_VOICES = [
    "am_michael", "am_adam", "am_puck", "am_fenrir", "am_liam", "am_echo",
    "am_eric", "am_onyx", "bm_george", "bm_daniel", "bm_lewis", "bm_fable",
]

DEFAULT_FEMALE = "af_heart"
DEFAULT_MALE = "am_michael"

SAMPLE_RATE = 24000


class KokoroTTS:
    def __init__(self):
        self._engine = None
        self._tried = False
        self._error = ""
        self.voices: list[str] = []
        self.attempts = 0
        self.failures = 0
        self.device = "cpu"

    # ----------------------------------------------------------------
    def _model_path(self):
        for name in MODEL_CANDIDATES:
            p = os.path.join(MODEL_DIR, name)
            if os.path.exists(p):
                return p
        return None

    def _build(self, Kokoro, model, voices):
        """
        Prefer the GPU. Speech synthesis on CUDA is several times faster than
        on CPU, which matters a lot when the dub has to keep up with a film.
        Falls back silently to CPU if CUDA isn't available.
        """
        try:
            import onnxruntime as ort

            available = ort.get_available_providers()
            if "CUDAExecutionProvider" in available:
                opts = ort.SessionOptions()
                opts.graph_optimization_level = \
                    ort.GraphOptimizationLevel.ORT_ENABLE_ALL
                session = ort.InferenceSession(
                    model,
                    sess_options=opts,
                    providers=["CUDAExecutionProvider", "CPUExecutionProvider"],
                )
                engine = Kokoro.from_session(session, voices)
                self.device = "cuda"
                log.info("Kokoro running on the GPU.")
                return engine
        except Exception as e:
            log.info("Kokoro GPU path unavailable (%s) - using the CPU.", e)

        self.device = "cpu"
        return Kokoro(model, voices)

    def load(self) -> bool:
        if self._engine is not None:
            return True
        if self._tried:
            return False
        self._tried = True

        model = self._model_path()
        voices = os.path.join(MODEL_DIR, VOICES_FILE)

        if not model or not os.path.exists(voices):
            self._error = ("Kokoro model files not found in server/models. "
                           "Run install_voices.bat for natural voices.")
            log.info(self._error)
            return False

        try:
            from kokoro_onnx import Kokoro
        except ImportError:
            self._error = ("kokoro-onnx is not installed. "
                           "Run install_voices.bat for natural voices.")
            log.info(self._error)
            return False

        try:
            log.info("Loading Kokoro voices from %s ...",
                     os.path.basename(model))
            self._engine = self._build(Kokoro, model, voices)
            try:
                self.voices = sorted(self._engine.get_voices())
            except Exception:
                self.voices = FEMALE_VOICES + MALE_VOICES
            log.info("Kokoro ready - %d voices.", len(self.voices))
            return True
        except Exception as e:
            self._error = f"Kokoro failed to load: {e}"
            log.warning(self._error)
            self._engine = None
            return False

    @property
    def available(self) -> bool:
        return self._engine is not None

    @property
    def error(self) -> str:
        return self._error

    # ----------------------------------------------------------------
    def pick_voice(self, gender: str, female: str = "", male: str = "") -> str:
        female = female or DEFAULT_FEMALE
        male = male or DEFAULT_MALE

        if gender == "female":
            chosen = female
        elif gender == "male":
            chosen = male
        else:
            # Unknown speaker: the male voice is the safer default, since a
            # female voice on a male character is more jarring than the
            # reverse in most films.
            chosen = male

        if self.voices and chosen not in self.voices:
            fallback = DEFAULT_FEMALE if gender == "female" else DEFAULT_MALE
            chosen = fallback if fallback in self.voices else self.voices[0]
        return chosen

    def synth(self, text: str, voice: str, speed: float = 1.0) -> bytes:
        """Returns a complete WAV file as bytes, or b'' on failure."""
        if not self.load():
            return b""

        self.attempts += 1

        text = (text or "").strip()
        if not text:
            return b""
        # Guard against a runaway line locking up the audio thread.
        if len(text) > 600:
            text = text[:600]

        try:
            samples, sr = self._engine.create(
                text, voice=voice, speed=float(speed), lang="en-us"
            )
        except Exception as e:
            self.failures += 1
            self._error = f"Kokoro couldn't speak: {e}"
            log.warning("Kokoro synth failed (%s): %s", voice, e)
            if self.failures == 1:
                log.warning("If this keeps happening, re-run install_voices.bat "
                            "- the pronunciation engine (espeak-ng) may be "
                            "missing.")
            return b""

        return to_wav(samples, sr)


def to_wav(samples: np.ndarray, sr: int) -> bytes:
    """Float32 [-1,1] numpy audio -> 16-bit mono WAV bytes."""
    samples = np.asarray(samples, dtype=np.float32).flatten()
    if samples.size == 0:
        return b""

    peak = float(np.max(np.abs(samples)))
    if peak > 1.0:
        samples = samples / peak

    pcm = (np.clip(samples, -1.0, 1.0) * 32767.0).astype("<i2")

    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(int(sr))
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


ENGINE = KokoroTTS()
