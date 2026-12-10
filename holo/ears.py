from collections import deque

import numpy as np
import sounddevice as sd
from faster_whisper import WhisperModel

SAMPLE_RATE = 16000
BLOCK_SEC = 0.1

# None = auto-detect (EN / ID / JP). Kalau hasilnya sering salah tebak bahasa
# (biasanya di kalimat pendek), paksa: LANGUAGE = "id" / "en" / "ja"
LANGUAGE = None

# "base" ringan buat CPU. Naikin ke "small" kalau hasilnya kurang akurat.
model = WhisperModel("base", device="cpu", compute_type="int8")


def _transcribe(audio):
    segments, _ = model.transcribe(
        audio,
        language=LANGUAGE,
        vad_filter=True,
        beam_size=5,
        condition_on_previous_text=False,
    )
    return " ".join(seg.text.strip() for seg in segments).strip()


def listen():
    """Mode lama: rekam sampai Enter ditekan."""
    chunks = []

    def callback(indata, frame_count, time_info, status):
        chunks.append(indata.copy())

    print("Listening... press Enter to stop.")
    with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", callback=callback):
        input()

    if not chunks:
        return ""

    audio = np.concatenate(chunks).flatten()
    return _transcribe(audio)


def listen_auto(silence_sec=1.0, wait_sec=10, max_sec=30, threshold=None):
    """Hands-free: mulai rekam pas ada suara, berhenti pas lo diem silence_sec detik.

    wait_sec  : nyerah kalau nggak ada yang ngomong selama ini (return "")
    max_sec   : batas durasi rekaman
    threshold : ambang volume. None = dikalibrasi otomatis dari noise ruangan
    """
    
    block = int(SAMPLE_RATE * BLOCK_SEC)
    preroll = deque(maxlen=3)   # simpan sedikit audio sebelum suara mulai, biar awal kata nggak kepotong

    chunks = []
    started = False
    silent = 0.0
    waited = 0.0

    with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", blocksize=block) as stream:
        if threshold is None:
            ambient = [float(np.abs(stream.read(block)[0]).mean()) for _ in range(5)]
            threshold = max(0.01, float(np.mean(ambient)) * 3)

        print("Listening...")
        while True:
            data, _ = stream.read(block)
            loud = float(np.abs(data).mean()) > threshold

            if not started:
                preroll.append(data.copy())
                if loud:
                    started = True
                    chunks.extend(preroll)
                    silent = 0.0
                else:
                    waited += BLOCK_SEC
                    if waited >= wait_sec:
                        return ""
                continue

            chunks.append(data.copy())
            silent = 0.0 if loud else silent + BLOCK_SEC
            if silent >= silence_sec or len(chunks) * BLOCK_SEC >= max_sec:
                break

    audio = np.concatenate(chunks).flatten()
    return _transcribe(audio)