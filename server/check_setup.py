"""
LiveDub setup check.

Tests your LM Studio connection exactly the way the dubbing server will,
then does a real test translation. Run this before watching anything.
"""

import json
import sys
import time

import httpx

from dub_server import clean_output, looks_like_reasoning

DEFAULT_URL = "http://127.0.0.1:8443/v1"


def main():
    url = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_URL
    url = url.rstrip("/")
    if not url.endswith("/v1"):
        url += "/v1"

    print()
    print("  LiveDub setup check")
    print("  " + "-" * 50)
    print(f"  Testing: {url}")
    print()

    # trust_env=False matches the dubbing server: no proxy interference.
    client = httpx.Client(trust_env=False, timeout=30.0)

    # ---- 1. Can we reach LM Studio at all? ------------------------------
    try:
        r = client.get(url + "/models")
        r.raise_for_status()
    except Exception as e:
        print("  [X] Cannot reach LM Studio.")
        print(f"      {type(e).__name__}: {e}")
        print()
        print("      Check that:")
        print("      - LM Studio's Developer tab shows Status: Running")
        print("      - the port matches (yours looked like 8443)")
        print("      - a model is loaded, not just the server started")
        print()
        input("  Press Enter to close.")
        return 1

    data = r.json()
    models = [m.get("id") for m in data.get("data", [])]

    if not models:
        print("  [X] LM Studio is running but no model is loaded.")
        print("      Load your model in LM Studio, then run this again.")
        print()
        input("  Press Enter to close.")
        return 1

    print("  [OK] LM Studio is reachable.")
    print()
    print("  Models available - copy one of these into the LiveDub popup:")
    for m in models:
        print(f"      {m}")
    print()

    model = models[0]
    print(f"  Testing a translation with: {model}")
    print()

    # ---- 2. Does a real translation work? -------------------------------
    system = (
        "You are a live subtitle translator for a movie. Translate the user's "
        "line into natural, spoken English. Output ONLY the translation, "
        "nothing else. Do not explain. Do not use any tools."
    )

    # A real movie-style line of Korean dialogue.
    src_name = "Korean"
    line = "지금 당장 여기서 나가야 해. 시간이 없어."

    def ask(messages, no_reasoning=True):
        payload = {
            "model": model,
            "messages": messages,
            "temperature": 0.2,
            "max_tokens": 512,
            "stream": False,
        }
        if no_reasoning:
            payload["reasoning_effort"] = "none"
            payload["chat_template_kwargs"] = {"enable_thinking": False}
            payload["enable_thinking"] = False
        return client.post(url + "/chat/completions", json=payload)

    sys_msgs = [{"role": "system", "content": system},
                {"role": "user", "content": line}]
    inline_msgs = [{"role": "user", "content": f"{system}\n\nLine:\n{line}"}]

    # Peel off unsupported features one at a time until the call goes through.
    no_reasoning = True
    messages = sys_msgs

    try:
        t0 = time.time()
        for _ in range(4):
            resp = ask(messages, no_reasoning=no_reasoning)
            if resp.status_code < 400:
                break

            body = resp.text.lower()
            if no_reasoning and ("reasoning" in body or "thinking" in body
                                 or "chat_template" in body or "unknown" in body
                                 or "unexpected" in body):
                print("  [i] Server won't take the no-thinking options; "
                      "retrying without them.")
                no_reasoning = False
                continue
            if messages is sys_msgs and "system" in body and "role" in body:
                print("  [i] This model refuses the system role (normal for "
                      "Gemma). LiveDub handles that automatically.")
                messages = inline_msgs
                continue
            break

        resp.raise_for_status()
        elapsed = time.time() - t0

        data = resp.json()
        choice = data["choices"][0]
        msg = choice.get("message", {}) or {}
        raw = (msg.get("content") or "").strip()
        if not raw:
            raw = (msg.get("reasoning_content") or msg.get("reasoning") or "").strip()

        thinking = looks_like_reasoning(raw)
        truncated = choice.get("finish_reason") == "length"
        out = clean_output(raw)

    except Exception as e:
        print("  [X] The translation call failed.")
        print(f"      {type(e).__name__}: {e}")
        print()
        input("  Press Enter to close.")
        return 1

    print(f"      {src_name} in : {line}")
    print(f"      English   : {out if out else '(nothing usable)'}")
    print(f"      Took     : {elapsed:.1f} seconds")
    print()

    ok = True

    if thinking or truncated:
        print("  [!] This model is THINKING OUT LOUD before answering.")
        print("      LiveDub strips the thinking out, but it wastes a lot of")
        print("      time and the dub will lag badly behind the picture.")
        print()
        print("      Fix it in LM Studio:")
        print("        - open the model's settings (gear next to the loaded model)")
        print("        - turn OFF 'Reasoning' / 'Thinking', or set effort to None")
        print("        - or load a non-reasoning 'Instruct' model instead")
        print()
        ok = False

    if not out:
        print("  [X] No usable translation came back.")
        print("      Turn reasoning off, or try a different model.")
        print()
        ok = False
        input("  Press Enter to close.")
        return 1

    if elapsed > 3.0:
        print(f"  [!] {elapsed:.1f}s per line is too slow for live dubbing.")
        print("      Aim for under 2s. Raise GPU offload in LM Studio, turn off")
        print("      reasoning, or use a smaller model (Gemma 3 4B).")
        print()
        ok = False

    if ok:
        print("  [OK] Everything works and it's fast enough. You're ready to dub.")
    else:
        print("  [i] It will still run, but fix the warnings above for a")
        print("      dub that keeps up with the picture.")
    print()
    print("  Put these in the LiveDub popup:")
    print(f"      LM Studio server      {url}")
    print(f"      LM Studio model name  {model}")
    print()
    input("  Press Enter to close.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
