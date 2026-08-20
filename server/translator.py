"""
Built-in translation, no LM Studio required.

Uses NLLB-200 (distilled, 600M) through CTranslate2 - the same fast inference
engine faster-whisper already uses. It's a purpose-built translation model, so
despite being ~20x smaller than a general-purpose LLM it translates at least as
well and runs perhaps ten times faster, comfortably on CPU.

Trade-off worth knowing: a dedicated translation model handles sentences, not
conversations. It has no memory of earlier lines, so it can't keep a character's
name consistent the way an LLM can. For subtitle-length movie dialogue that
rarely matters, and the speed is worth far more.

LM Studio remains available as an option for anyone who prefers an LLM.
"""

import logging
import os
import re

log = logging.getLogger("livedub.translator")

# transformers is chatty about PyTorch and tokenizer regexes; neither matters
# here, since we only use it for tokenising. This must be set before
# transformers is imported anywhere.
os.environ.setdefault("TRANSFORMERS_VERBOSITY", "error")
os.environ.setdefault("TRANSFORMERS_NO_ADVISORY_WARNINGS", "1")

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL_DIR = os.environ.get("LIVEDUB_MT_DIR", os.path.join(HERE, "models", "nllb"))

# Community CTranslate2 conversions, tried in order. More than one because
# any single community repo can disappear.
CANDIDATE_REPOS = [
    "entai2965/nllb-200-distilled-600M-ctranslate2",
    "JustFrederik/nllb-200-distilled-600M-ct2-int8",
    "mijuanlo/nllb-200-distilled-600M-ct2-int8",
    "Serkan007/CTranslate2-nllb-200-int8",
]

# The tokenizer is small and always available from the original model.
TOKENIZER_REPO = "facebook/nllb-200-distilled-600M"
TOKENIZER_FILES = [
    "tokenizer.json", "tokenizer_config.json",
    "sentencepiece.bpe.model", "special_tokens_map.json",
]

CT2_FILES = ["model.bin", "config.json", "shared_vocabulary.*", "vocabulary.*"]

# Whisper reports ISO codes; NLLB wants FLORES-200 codes.
FLORES = {
    "en": "eng_Latn", "ko": "kor_Hang", "ja": "jpn_Jpan", "zh": "zho_Hans",
    "yue": "yue_Hant", "hi": "hin_Deva", "ur": "urd_Arab", "ar": "arb_Arab",
    "es": "spa_Latn", "fr": "fra_Latn", "de": "deu_Latn", "ru": "rus_Cyrl",
    "pt": "por_Latn", "it": "ita_Latn", "tr": "tur_Latn", "fa": "pes_Arab",
    "bn": "ben_Beng", "ta": "tam_Taml", "te": "tel_Telu", "th": "tha_Thai",
    "vi": "vie_Latn", "id": "ind_Latn", "ms": "zsm_Latn", "pl": "pol_Latn",
    "nl": "nld_Latn", "sv": "swe_Latn", "da": "dan_Latn", "no": "nob_Latn",
    "fi": "fin_Latn", "cs": "ces_Latn", "el": "ell_Grek", "he": "heb_Hebr",
    "hu": "hun_Latn", "ro": "ron_Latn", "uk": "ukr_Cyrl", "bg": "bul_Cyrl",
    "hr": "hrv_Latn", "sr": "srp_Cyrl", "sk": "slk_Latn", "sl": "slv_Latn",
    "lt": "lit_Latn", "lv": "lvs_Latn", "et": "est_Latn", "ml": "mal_Mlym",
    "kn": "kan_Knda", "mr": "mar_Deva", "gu": "guj_Gujr", "pa": "pan_Guru",
    "ne": "npi_Deva", "si": "sin_Sinh", "km": "khm_Khmr", "my": "mya_Mymr",
    "lo": "lao_Laoo", "ka": "kat_Geor", "hy": "hye_Armn", "az": "azj_Latn",
    "kk": "kaz_Cyrl", "uz": "uzn_Latn", "mn": "khk_Cyrl", "sw": "swh_Latn",
    "am": "amh_Ethi", "yo": "yor_Latn", "zu": "zul_Latn", "af": "afr_Latn",
    "tl": "tgl_Latn", "ca": "cat_Latn", "eu": "eus_Latn", "gl": "glg_Latn",
    "is": "isl_Latn", "ga": "gle_Latn", "cy": "cym_Latn", "sq": "als_Latn",
    "mk": "mkd_Cyrl", "be": "bel_Cyrl", "bs": "bos_Latn",
}

# Target language by name, as typed in the popup.
TARGET_BY_NAME = {
    "english": "eng_Latn", "spanish": "spa_Latn", "french": "fra_Latn",
    "german": "deu_Latn", "italian": "ita_Latn", "portuguese": "por_Latn",
    "russian": "rus_Cyrl", "arabic": "arb_Arab", "hindi": "hin_Deva",
    "urdu": "urd_Arab", "chinese": "zho_Hans", "japanese": "jpn_Jpan",
    "korean": "kor_Hang", "turkish": "tur_Latn", "dutch": "nld_Latn",
    "polish": "pol_Latn", "indonesian": "ind_Latn", "vietnamese": "vie_Latn",
    "thai": "tha_Thai", "bengali": "ben_Beng", "tamil": "tam_Taml",
}


def flores_code(lang: str, default: str = "eng_Latn") -> str:
    if not lang:
        return default

    lang = lang.strip()

    # Already a FLORES code such as "kor_Hang". These are case-sensitive, so
    # return it untouched rather than lower-casing it.
    if "_" in lang:
        return lang

    key = lang.lower()
    if key in FLORES:
        return FLORES[key]
    if key in TARGET_BY_NAME:
        return TARGET_BY_NAME[key]
    return default


def installed() -> bool:
    return os.path.exists(os.path.join(MODEL_DIR, "model.bin"))


# NLLB is trained on single sentences. Hand it two and it will often translate
# the first and silently drop the rest - so we split, translate each, rejoin.
# Two rules, because CJK and Latin punctuate differently:
#   - CJK ends a sentence with 。！？ and no following space
#   - Latin needs whitespace after . ! ? so "3.5" isn't split in two
_SENTENCE_END = re.compile(r"(?<=[。！？])\s*|(?<=[.!?…])[\s　]+")
_MIN_SENTENCE_CHARS = 2


def split_sentences(text: str, max_chars: int = 220) -> list[str]:
    parts = [p.strip() for p in _SENTENCE_END.split(text) if p.strip()]
    if not parts:
        return [text] if text.strip() else []

    # Glue stray fragments ("Yes.", "Ah.") onto their neighbour so we don't
    # translate meaningless scraps in isolation.
    merged: list[str] = []
    for p in parts:
        if merged and len(p) < _MIN_SENTENCE_CHARS:
            merged[-1] = merged[-1] + " " + p
        else:
            merged.append(p)

    # Anything still too long for one pass gets broken at clause boundaries.
    out: list[str] = []
    for p in merged:
        while len(p) > max_chars:
            cut = max(p.rfind(", ", 0, max_chars), p.rfind("; ", 0, max_chars),
                      p.rfind(" ", 0, max_chars))
            if cut <= 0:
                cut = max_chars
            out.append(p[:cut].strip())
            p = p[cut:].strip()
        if p:
            out.append(p)
    return out


class LocalTranslator:
    def __init__(self):
        self._engine = None
        self._tokenizers: dict = {}
        self._tried = False
        self._error = ""
        self.device = "cpu"

    @property
    def available(self) -> bool:
        return self._engine is not None

    @property
    def error(self) -> str:
        return self._error

    def load(self) -> bool:
        if self._engine is not None:
            return True
        if self._tried:
            return False
        self._tried = True

        if not installed():
            self._error = ("Built-in translator not installed. Run "
                           "install_translator.bat, or switch to LM Studio.")
            log.info(self._error)
            return False

        try:
            import ctranslate2
        except ImportError:
            self._error = "ctranslate2 missing - run install_translator.bat"
            log.warning(self._error)
            return False

        device = "cpu"
        compute = "int8"
        try:
            if ctranslate2.get_cuda_device_count() > 0:
                device = "cuda"
                compute = "int8_float16"
        except Exception:
            pass

        try:
            log.info("Loading built-in translator on %s ...", device)
            self._engine = ctranslate2.Translator(
                MODEL_DIR, device=device, compute_type=compute
            )
            self.device = device
            log.info("Built-in translator ready.")
            return True
        except Exception as e:
            self._error = f"Translator failed to load: {e}"
            log.warning(self._error)
            self._engine = None
            return False

    def _tokenizer(self, src_code: str):
        """One tokenizer per source language - the src_lang is baked in."""
        if src_code in self._tokenizers:
            return self._tokenizers[src_code]

        from transformers import AutoTokenizer

        tok = AutoTokenizer.from_pretrained(MODEL_DIR, src_lang=src_code)
        self._tokenizers[src_code] = tok
        return tok

    def translate(self, text: str, src_lang: str, target_lang: str) -> str:
        if not self.load():
            return ""

        text = (text or "").strip()
        if not text:
            return ""
        if len(text) > 1000:
            text = text[:1000]

        src_code = flores_code(src_lang, "eng_Latn")
        tgt_code = flores_code(target_lang, "eng_Latn")

        # Nothing to do if it's already the target language.
        if src_code == tgt_code:
            return text

        sentences = split_sentences(text)
        if not sentences:
            return ""

        try:
            tok = self._tokenizer(src_code)

            # All sentences go through in a single batch, so splitting costs
            # almost nothing compared to one long call.
            batch = [tok.convert_ids_to_tokens(tok.encode(s)) for s in sentences]

            results = self._engine.translate_batch(
                batch,
                target_prefix=[[tgt_code]] * len(batch),
                beam_size=2,
                max_decoding_length=256,
            )

            pieces = []
            for res in results:
                out_tokens = res.hypotheses[0]
                # Drop the language tag the model echoes back first.
                if out_tokens and out_tokens[0] == tgt_code:
                    out_tokens = out_tokens[1:]
                piece = tok.decode(tok.convert_tokens_to_ids(out_tokens),
                                   skip_special_tokens=True).strip()
                if piece:
                    pieces.append(piece)

            return " ".join(pieces).strip()
        except Exception as e:
            self._error = f"Translation failed: {e}"
            log.warning("Built-in translation failed: %s", e)
            return ""


ENGINE = LocalTranslator()
