import os
import requests

import holo.config  # noqa: F401

_BASE_URL = os.environ.get("BRAIN_URL", "http://127.0.0.1:8000/chat").removesuffix("/chat")
URL = f"{_BASE_URL}/chat_stream"


def ask(text, speak=True):
    with requests.post(URL, json={"text": text, "source": "vscode", "speak": speak},
                       stream=True, timeout=600) as r:
        r.raise_for_status()
        r.encoding = "utf-8"
        for piece in r.iter_content(chunk_size=None, decode_unicode=True):
            if piece:
                print(piece, end="", flush=True)
    print()


def main():
    from holo.ears import listen

    print("Enter = talk or type")
    while True:
        user = input("chat> ").strip()
        if not user:
            user = listen()
            if not user:
                continue
            print(f"you said: {user}")

        if user.lower().strip(".,!? ") in ("quit", "exit", "bye", "goodbye"):
            break

        try:
            ask(user)
        except Exception as e:
            print(f"(otaknya lagi nggak nyambung: {e})")

if __name__ == "__main__":
    main()