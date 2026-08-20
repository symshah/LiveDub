"""
Downloads the Kokoro neural voice model.

Two files, from the kokoro-onnx project's official GitHub release:
    kokoro-v1.0.onnx   ~310 MB   the speech model
    voices-v1.0.bin    ~27 MB    26 voice styles

Both land in server/models/ and are used entirely offline afterwards.
"""

import os
import sys

import httpx

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL_DIR = os.path.join(HERE, "models")

BASE = ("https://github.com/thewh1teagle/kokoro-onnx/releases/download/"
        "model-files-v1.0")

FILES = [
    ("kokoro-v1.0.onnx", f"{BASE}/kokoro-v1.0.onnx"),
    ("voices-v1.0.bin", f"{BASE}/voices-v1.0.bin"),
]


def human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f}{unit}"
        n /= 1024
    return f"{n:.1f}TB"


def download(name, url, dest):
    if os.path.exists(dest) and os.path.getsize(dest) > 1_000_000:
        print(f"  [OK] {name} already downloaded.")
        return True

    tmp = dest + ".part"
    print(f"  Downloading {name} ...")
    try:
        with httpx.stream("GET", url, follow_redirects=True,
                          timeout=60.0, trust_env=False) as r:
            r.raise_for_status()
            total = int(r.headers.get("content-length", 0))
            done = 0
            with open(tmp, "wb") as f:
                for chunk in r.iter_bytes(1 << 20):
                    f.write(chunk)
                    done += len(chunk)
                    if total:
                        pct = done * 100 // total
                        print(f"\r    {pct:3d}%  {human(done)} / {human(total)}",
                              end="", flush=True)
                    else:
                        print(f"\r    {human(done)}", end="", flush=True)
        print()
        os.replace(tmp, dest)
        return True
    except Exception as e:
        print()
        print(f"  [X] Failed to download {name}: {e}")
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
        return False


def main():
    print()
    print("  LiveDub - natural voices")
    print("  " + "-" * 50)
    print("  Downloading the Kokoro speech model (~340 MB total).")
    print("  This happens once. Afterwards everything runs offline.")
    print()

    os.makedirs(MODEL_DIR, exist_ok=True)

    ok = True
    for name, url in FILES:
        if not download(name, url, os.path.join(MODEL_DIR, name)):
            ok = False

    if not ok:
        print()
        print("  Download failed. Check your internet connection and re-run.")
        print("  LiveDub still works with the basic Windows voices.")
        return 1

    print()
    print("  Testing the voices ...")

    sys.path.insert(0, HERE)
    import tts

    if not tts.ENGINE.load():
        print(f"  [X] {tts.ENGINE.error}")
        return 1

    wav = tts.ENGINE.synth("The voices are working. Enjoy your movie.",
                           tts.DEFAULT_FEMALE)
    if not wav:
        print("  [X] The model loaded but produced no audio.")
        return 1

    sample = os.path.join(MODEL_DIR, "voice_sample.wav")
    with open(sample, "wb") as f:
        f.write(wav)

    print(f"  [OK] Natural voices installed. {len(tts.ENGINE.voices)} voices.")
    print(f"       Sample saved: {sample}")
    print("       Play it to hear what the dub will sound like.")
    print()
    return 0


if __name__ == "__main__":
    code = main()
    # setup.bat runs this unattended, so don't block waiting for a keypress.
    if "--quiet" not in sys.argv:
        input("  Press Enter to close.")
    sys.exit(code)
