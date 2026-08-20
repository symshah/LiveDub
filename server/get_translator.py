"""
Downloads the built-in translation model (NLLB-200 distilled, ~600M).

About 1.2 GB depending on which conversion is used. After this, LiveDub no
longer needs LM Studio at all.

Several community conversions are tried in turn, because any one of them can
disappear. The model is only accepted once it has actually translated a test
sentence.
"""

import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import translator  # noqa: E402


def clear(path):
    if os.path.isdir(path):
        shutil.rmtree(path, ignore_errors=True)


def fetch(repo, dest) -> bool:
    from huggingface_hub import snapshot_download

    print(f"  Trying {repo} ...")
    try:
        snapshot_download(
            repo_id=repo,
            local_dir=dest,
            allow_patterns=["*.bin", "*.json", "*.model", "*.txt"],
            max_workers=4,
        )
        return True
    except Exception as e:
        print(f"    unavailable ({type(e).__name__}: {str(e)[:90]})")
        return False


def ensure_tokenizer(dest) -> bool:
    """The CT2 conversions don't always bundle the tokenizer."""
    if os.path.exists(os.path.join(dest, "tokenizer.json")) or \
       os.path.exists(os.path.join(dest, "sentencepiece.bpe.model")):
        return True

    from huggingface_hub import hf_hub_download

    print("  Fetching the tokenizer ...")
    got_any = False
    for name in translator.TOKENIZER_FILES:
        try:
            p = hf_hub_download(repo_id=translator.TOKENIZER_REPO, filename=name)
            shutil.copy(p, os.path.join(dest, name))
            got_any = True
        except Exception:
            pass  # not every file exists in every revision
    return got_any


def verify() -> bool:
    """Load it and actually translate something."""
    print()
    print("  Testing the translator ...")

    translator.ENGINE = translator.LocalTranslator()
    if not translator.ENGINE.load():
        print(f"  [X] {translator.ENGINE.error}")
        return False

    cases = [
        ("ko", "지금 당장 여기서 나가야 해. 시간이 없어."),
        ("ko", "그 사람을 믿으면 안 돼요."),
    ]

    ok = True
    for lang, line in cases:
        t0 = time.time()
        out = translator.ENGINE.translate(line, lang, "English")
        dt = time.time() - t0
        if not out:
            print(f"  [X] No translation for: {line}")
            ok = False
            continue
        print(f"      {line}")
        print(f"      -> {out}   ({dt:.2f}s)")
    return ok


def main():
    print()
    print("  LiveDub - built-in translator")
    print("  " + "-" * 52)
    print("  Downloading NLLB-200, a dedicated translation model.")
    print("  About 1.2 GB, once. After this you won't need LM Studio.")
    print()

    dest = translator.MODEL_DIR
    os.makedirs(dest, exist_ok=True)

    if translator.installed() and verify():
        print()
        print("  [OK] Already installed and working.")
        return 0

    for repo in translator.CANDIDATE_REPOS:
        clear(dest)
        os.makedirs(dest, exist_ok=True)

        if not fetch(repo, dest):
            continue
        if not os.path.exists(os.path.join(dest, "model.bin")):
            print("    no model.bin in that repo, trying the next one")
            continue
        if not ensure_tokenizer(dest):
            print("    couldn't get a tokenizer, trying the next one")
            continue
        if verify():
            print()
            print(f"  [OK] Built-in translator installed from {repo}")
            print()
            print("  In the LiveDub popup, set Translator to 'Built-in'.")
            print("  LM Studio is no longer required.")
            return 0
        print("    that conversion didn't work, trying the next one")

    clear(dest)
    print()
    print("  [X] Could not install the built-in translator.")
    print("      LiveDub still works - leave Translator set to 'LM Studio'.")
    return 1


if __name__ == "__main__":
    code = main()
    print()
    # setup.bat runs this unattended, so don't block waiting for a keypress.
    if "--quiet" not in sys.argv:
        input("  Press Enter to close.")
    sys.exit(code)
