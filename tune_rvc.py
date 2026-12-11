"""Bikin sampel suara RVC dengan beberapa nilai transpose, simpan ke data/tune/.
Jalankan setelah RVC WebUI nyala:  python tune_rvc.py
"""
import asyncio
import os

import holo.config  # noqa: F401
from holo import rvc, voice
from holo.config import data_path

SAMPLES = {
    "EN": "Hey, you're here. I was just getting comfy, wanna play something?",
    "ID": "Lagi santai aja sambil ngemil. Kamu sendiri udah makan belum?",
    "JP": "そっか、おつかれさま。ちょっと休んで、お菓子でも食べようよ。",
}
TRANSPOSES = [0, 3, 6, 9, 12]


def main():
    out_dir = os.path.join(data_path(), "tune")
    os.makedirs(out_dir, exist_ok=True)

    for lang, text in SAMPLES.items():
        base = os.path.join(out_dir, f"{lang}_base")
        try:
            src, _ = asyncio.run(voice._tts(text, base))
        except Exception as e:
            print(f"[{lang}] TTS gagal: {e}")
            continue
        print(f"[{lang}] suara dasar: {src}")

        for t in TRANSPOSES:
            dst = os.path.join(out_dir, f"{lang}_t{t}.wav")
            try:
                rvc.convert(src, dst, t)
                print(f"[{lang}] transpose {t:>2} -> {dst}")
            except Exception as e:
                print(f"[{lang}] transpose {t} gagal: {e}")
                break

    print(f"\nSelesai. Dengerin file di: {out_dir}")


if __name__ == "__main__":
    main()