import asyncio
import os
import queue
import re
import tempfile
import threading
import uuid

os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"

import edge_tts
import pygame
import requests

from holo import rvc
from holo.config import env_bool, env_int

EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001FAFF"
    "\U0001F000-\U0001F2FF"
    "\U0001F1E6-\U0001F1FF"   
    "\u2600-\u27BF"           
    "\u2B00-\u2BFF"           
    "\u200d\ufe0f\u20e3"      
    "]+",
    flags=re.UNICODE,
)

def clean_for_tts(text):
    text = EMOJI_RE.sub("", text)
    text = re.sub(r"[*_`#]", "", text)    # simbol
    return re.sub(r"\s{2,}", " ", text).strip()

#CADANGAN 
TTS_STYLE = {
    "EN": {"voice": "en-US-AnaNeural", "rate": "+0%", "pitch": "-2Hz", "volume": "-10%"},
    "ID": {"voice": "id-ID-GadisNeural", "rate": "-5%", "pitch": "-2Hz", "volume": "-10%"},
    "JP": {"voice": "ja-JP-NanamiNeural", "rate": "+0%", "pitch": "+0Hz", "volume": "+0%"},
}

#FROM VOICEVOX
VOICEVOX_URL = os.environ.get("VOICEVOX_URL", "http://127.0.0.1:50021")
VOICEVOX_SPEAKER = env_int("VOICEVOX_SPEAKER", 14)    #Change id for diff voice
VOICEVOX_ON = env_bool("VOICEVOX_ON", False)          #set True di .env kalau VOICEVOX jalan

RVC_ON = env_bool("RVC_ON", False)                    #set True di .env kalau RVC jalan

# nada per bahasa: minus = lebih rendah, plus = lebih tinggi (12 = 1 oktaf)
RVC_TRANSPOSE = {
    "EN": env_int("RVC_TRANSPOSE_EN", 3),
    "ID": env_int("RVC_TRANSPOSE_ID", 3),
    "JP": env_int("RVC_TRANSPOSE_JP", 6),
}

ID_WORDS = {"gw", "gue", "lo", "lu", "aku", "kamu", "kau", "yang", "nggak", "ngga", "gak", "ga", "dong", "deh", "sih",
            "apa", "ini", "itu", "dan", "tolong", "bisa", "udah", "belum", "kenapa", "gimana", "banget", "aja", "lagi",
            "kemaren", "besok", "hari", "dengan", "untuk", "tidak", "saya", "kok", "ya", "nih", "tuh", "bukan", "iya"}

_lang_lock = threading.Lock()
_last_lang = "EN"

def detect_lang(text):
    global _last_lang
    with _lang_lock:
        if re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", text):
            _last_lang = "JP"
        else:
            words = re.findall(r"[a-z]+", text.lower())
            if any(w in ID_WORDS for w in words):
                _last_lang = "ID"
            elif len(text.strip()) >= 20:
                try:
                    from langdetect import detect, DetectorFactory
                    DetectorFactory.seed = 0
                    _last_lang = "ID" if detect(text) == "id" else "EN"
                except Exception:
                    pass
        return _last_lang


_text_q = queue.Queue()
_audio_q = queue.Queue()
_player_lock = threading.Lock()
_player_started = False


def _ensure_player():
    global _player_started
    if _player_started:
        return
    with _player_lock:
        if _player_started:
            return
        pygame.mixer.init()
        threading.Thread(target=_synth_worker, daemon=True).start()
        threading.Thread(target=_play_worker, daemon=True).start()
        _player_started = True


def _voicevox_save(text, path):
    q = requests.post(f"{VOICEVOX_URL}/audio_query", 
                      params={"text": text, "speaker": VOICEVOX_SPEAKER}, timeout = 10)
    q.raise_for_status()

    query = q.json()
    query["speedScale"] = 1.0
    query["pitchScale"] = -0.05
    query["intonationScale"] = 0.9
    query["volumeScale"] = 0.7

    s = requests.post(f"{VOICEVOX_URL}/synthesis",
                      params={"speaker": VOICEVOX_SPEAKER},
                      json=query, timeout=30)
    
    s.raise_for_status()
    with open(path, "wb") as f:
        f.write(s.content)

async def _save(text, base):
    path, lang = await _tts(text, base)
    if not RVC_ON:
        return path
    try:
        out = await asyncio.to_thread(rvc.convert, path, base + "_rvc.wav",
                                      RVC_TRANSPOSE[lang])
    except Exception as e:
        print(f"\n[RVC error, pakai suara TTS biasa: {e}]")
        return path
    try:
        os.remove(path)
    except OSError:
        pass
    return out


async def _tts(text, base):
    lang = detect_lang(text)
    if lang == "JP" and VOICEVOX_ON:
        path = base + ".wav"
        try:
            await asyncio.to_thread(_voicevox_save, text, path)
            return path, lang
        except Exception as e:
            print(f"\n[VOICEVOX error, fallback ke edge-tts: {e}]")

    st = TTS_STYLE[lang]
    path = base + ".mp3"
    await edge_tts.Communicate(
        text, st["voice"], rate=st["rate"], pitch=st["pitch"], volume=st["volume"]
    ).save(path)
    return path, lang


def _synth_worker():
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    while True:
        text = _text_q.get()
        base = os.path.join(tempfile.gettempdir(), f"tts_{uuid.uuid4().hex}")
        try:
            path = loop.run_until_complete(_save(text, base))
            if path:
                _audio_q.put(path)
        except Exception as e:
            print(f"\n[TTS synth error: {e}]")
        finally:
            _text_q.task_done()


def _play_worker():
    while True:
        path = _audio_q.get()
        try:
            if path:
                pygame.mixer.music.load(path)
                pygame.mixer.music.play()
                while pygame.mixer.music.get_busy():
                    pygame.time.wait(30)
                pygame.mixer.music.unload()
        except Exception as e:
            print(f"\n[TTS play error: {e}]")
        finally:
            if path and os.path.exists(path):
                try:
                    os.remove(path)
                except OSError:
                    pass
            _audio_q.task_done()


def speak(text):
    text = clean_for_tts(text)
    if text:
        _ensure_player()
        _text_q.put(text)


def wait_until_done():
    if not _player_started:
        return
    _text_q.join()
    _audio_q.join()

def synth_file(text):
    text = clean_for_tts(text)
    if not text:
        return None
    base = os.path.join(tempfile.gettempdir(), f"vc_{uuid.uuid4().hex}")
    return asyncio.run(_save(text, base))
