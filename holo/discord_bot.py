import asyncio
import os
import re
import threading
import time

import discord
import numpy as np
import requests
from discord import app_commands
from discord.ext import voice_recv
from faster_whisper.vad import VadOptions, get_speech_timestamps

from holo import timer
from holo.config import env_bool, env_int, env_int_set
from holo.live_chat import TwitchChatReader
from holo.minigame import MiniGameManager
from holo.osu import OsuWatcher
from holo.screen_eye import ScreenEye
from holo.voice import synth_file
from holo.schedule import reminders_to_send, mark_reminded, reminder_text
from holo.tools import grab_screen, prep_image, SUPPORTED_DOCS, UPLOAD_DIR


TOKEN = os.environ.get("DISCORD_TOKEN", "").strip()
OWNER_ID = env_int("DISCORD_OWNER_ID", 0)
BOT_NAME = os.environ.get("BOT_NAME", "Holo")
BRAIN_URL = os.environ.get("BRAIN_URL", "http://127.0.0.1:8000/chat")
BASE_URL = BRAIN_URL.removesuffix("/chat")
STREAM_URL = BASE_URL + "/chat_stream"
INGEST_URL = BASE_URL + "/ingest"
IDLE_URL = BASE_URL + "/idle"
STATE_URL = BASE_URL + "/state"
SENTENCE_END = re.compile(r"(?<=[.!?])\s+|(?<=[。！？])\s*")

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
IDLE_MINUTES = env_int("IDLE_MINUTES", 15)      # 0 = matiin idle chatter
YAP_SECONDS = env_int("YAP_SECONDS", 45)        # jeda default !yap on
WATCH_MINUTES = env_int("WATCH_MINUTES", 2)     # jeda default !watch on
TWITCH_CHANNEL = os.environ.get("TWITCH_CHANNEL", "").strip()
TWITCH_POLL_SEC = env_int("TWITCH_POLL_SEC", 12)
OSU_ON = env_bool("OSU_ON", False)              # nyalain komentator osu! (butuh tosu jalan)
OSU_STALE_SEC = 20                              # event non-penting yang lebih tua dari ini dibuang
DEFAULT_IMAGE_TEXT = "Tolong lihat gambar ini dan jelasin."
MAX_UPLOAD = 20 * 1024 * 1024

# ID Discord temen yang boleh ngobrol sama Holo (diisi di .env: DISCORD_FRIEND_IDS=123,456)
FRIEND_IDS = env_int_set("DISCORD_FRIEND_IDS")
ALLOWED = ({OWNER_ID} if OWNER_ID else set()) | FRIEND_IDS

# Kata pemicu di server. \b = batas kata, jadi "hologram" nggak ikut kepancing.
NAME_RE = re.compile(r"\bholo+\b", re.IGNORECASE)

# ---------------- HEARING ----------------
SILENCE_SEC = 0.9      # diem segini lama = selesai ngomong
MAX_SEC = 30           # batas durasi satu ucapan
VAD = VadOptions(
    threshold=0.5,                 # naikin (0.6-0.7) kalau noise masih kebaca, turunin kalau suara pelan kelewat
    min_speech_duration_ms=200,    # lebih pendek dari ini dianggap bukan ngomong
    min_silence_duration_ms=300,
    speech_pad_ms=0,
)
MUTE_TAIL = 0.6        # tetap bisu sebentar setelah bot selesai ngomong
BARGE_IN = True        # True = bisa motong omongan bot. Matiin kalau pakai speaker (suara bot bisa kedengeran mic)
BARGE_OWNER_ONLY = env_bool("BARGE_OWNER_ONLY", False)
BARGE_SEC = 0.4        # harus ngomong segini lama dulu baru bot berhenti (biar batuk/klik nggak ngeganggu)
HALLUCINATIONS = {"thank you", "thanks for watching", "you", "bye", "ご視聴ありがとうございました",
                  "terima kasih", "terima kasih telah menonton"}

intents = discord.Intents.default()
intents.message_content = True
client = discord.Client(intents=intents)
tree = app_commands.CommandTree(client)
speak_lock = asyncio.Lock()
listener_task = None
turn_task = None        # giliran yang lagi jalan (STT -> otak -> ngomong)
REMIND_CHECK_SEC = env_int("REMIND_CHECK_SEC", 1800)   # cek jadwal tiap 30 menit
reminder_task = None
timer_task = None
idle_task = None
watch_task = None
yap_task = None
twitch_task = None
twitch_reader = None
osu_watcher = None
osu_task = None
osu_q = asyncio.Queue()
osu_enabled = True
EYE_ON = env_bool("EYE_ON", False)              # True = pantau window/layar 1 detik otomatis saat bot nyala
screen_eye = None
eye_task = None
eye_q = asyncio.Queue()
games = MiniGameManager()
active_channel = None
watch_enabled = False
watch_interval_sec = max(1, WATCH_MINUTES) * 60
last_watch = 0.0
yap_enabled = False
yap_interval_sec = max(15, YAP_SECONDS)
last_activity = 0.0      # kapan owner terakhir ngomong / ngetik
idle_done = True         # True = jangan ngomong duluan sampai owner aktif lagi


def touch():
    global last_activity, idle_done
    last_activity = time.monotonic()
    idle_done = False


def _push_state_sync(status=None, text=None):
    try:
        payload = {}
        if status is not None:
            payload["status"] = status
        if text is not None:
            payload["text"] = text
        if payload:
            requests.post(STATE_URL, json=payload, timeout=2)
    except Exception:
        pass


async def push_state(status=None, text=None):
    await asyncio.to_thread(_push_state_sync, status, text)


# ---------------- STATE MIC ----------------
class Mic:
    def __init__(self):
        self.lock = threading.Lock()
        self.state = "idle"        # idle | thinking (audio dibuang) | speaking (audio dipantau buat interrupt)
        self.interrupted = False
        self.mute_until = 0.0
        self.buffers = {}          # user_id -> {"chunks": [], "last_packet": 0.0, "name": str}

    def reset(self):
        with self.lock:
            self.buffers.clear()


mic = Mic()


def finish_turn():
    """Dipanggil tiap giliran selesai. Kalau diinterupsi, audio dibiarkan biar jadi giliran berikutnya."""
    mic.state = "idle"
    if mic.interrupted:
        mic.interrupted = False
    else:
        mic.mute_until = time.monotonic() + MUTE_TAIL
        mic.reset()


def pcm_to_16k(pcm):
    """48kHz stereo int16 -> 16kHz mono float32 (format yang diminta Whisper)."""
    a = np.frombuffer(pcm, dtype=np.int16).reshape(-1, 2).astype(np.float32) / 32768.0
    mono = a.mean(axis=1)
    n = len(mono) // 3 * 3
    return mono[:n].reshape(-1, 3).mean(axis=1)


def on_audio(user, data):
    """Dipanggil dari thread lain tiap ada paket 20ms. Jangan kerjain yang berat di sini."""
    if not user or user.id not in ALLOWED:
        return
    if mic.state == "thinking" or time.monotonic() < mic.mute_until:
        return

    chunk = pcm_to_16k(data.pcm)
    now = time.monotonic()
    with mic.lock:
        buf = mic.buffers.get(user.id)
        if buf is None:
            buf = {"chunks": [], "last_packet": now, "name": user.display_name}
            mic.buffers[user.id] = buf
        buf["chunks"].append(chunk)
        buf["last_packet"] = now
        buf["name"] = user.display_name


def take_utterance():
    """Kalau ada speaker yang udah selesai ngomong, kembalikan (uid, display_name, audio), kalau belum None."""
    with mic.lock:
        snapshot = [
            (uid, buf["name"], list(buf["chunks"]), buf["last_packet"])
            for uid, buf in mic.buffers.items()
            if buf["chunks"]
        ]
    if not snapshot:
        return None

    now = time.monotonic()
    for uid, name, chunks, last_packet in snapshot:
        audio = np.concatenate(chunks)
        speech = get_speech_timestamps(audio, VAD)

        if not speech:
            with mic.lock:
                buf = mic.buffers.get(uid)
                if buf:
                    if now - last_packet > 5.0:
                        mic.buffers.pop(uid, None)
                    else:
                        del buf["chunks"][:-50]   # cuma noise: sisain ~1 detik terakhir biar awal kata nggak kepotong
            continue

        # diem = ekor audio tanpa suara + waktu sejak paket terakhir (Discord berhenti kirim kalau hening)
        silence = (len(audio) - speech[-1]["end"]) / 16000 + (now - last_packet)
        if silence < SILENCE_SEC and len(audio) / 16000 < MAX_SEC:
            continue

        with mic.lock:
            mic.buffers.pop(uid, None)
        return uid, name, audio

    return None


def barge_in_detected():
    """True kalau ada speaker yang udah ngomong >= BARGE_SEC selagi bot ngomong."""
    with mic.lock:
        snapshot = [
            (uid, list(buf["chunks"]))
            for uid, buf in mic.buffers.items()
            if buf["chunks"] and (not BARGE_OWNER_ONLY or uid == OWNER_ID)
        ]
    if not snapshot:
        return False

    for uid, chunks in snapshot:
        audio = np.concatenate(chunks)
        speech = get_speech_timestamps(audio, VAD)
        voiced = sum(t["end"] - t["start"] for t in speech) / 16000
        if voiced >= BARGE_SEC:
            return True
        with mic.lock:
            buf = mic.buffers.get(uid)
            if buf and len(buf["chunks"]) > 250:      # ~5 detik tanpa ngomong beneran: buang yang lama
                del buf["chunks"][:-100]
    return False


def _friends_in_vc(vc):
    if not vc or not getattr(vc, "channel", None):
        return False
    return any(not m.bot and m.id != OWNER_ID for m in vc.channel.members)


def _osu_game_context():
    if osu_watcher and osu_enabled:
        return osu_watcher.context()
    return ""


def _screen_context():
    if screen_eye and screen_eye.enabled:
        return screen_eye.context()
    return ""


# ---------------- BRAIN ----------------
def ask_brain(text, user_id="owner", user_name="", images=None, show_overlay=False,
              game_context="", screen_context=""):
    r = requests.post(BRAIN_URL, json={"text": text, "source": "discord", "speak": False,
                                       "user_id": user_id, "user_name": user_name,
                                       "images": images or [], "show_overlay": show_overlay,
                                       "game_context": game_context,
                                       "screen_context": screen_context}, timeout=600)
    r.raise_for_status()
    return r.json()["reply"]


def ingest_via_brain(path, name):
    r = requests.post(INGEST_URL, json={"path": path, "name": name}, timeout=600)
    r.raise_for_status()
    return r.json()["reply"]


async def handle_attachments(message):
    """Gambar -> base64 (dikembalikan). Dokumen -> disimpan lalu dibaca server. Return list gambar."""
    images = []
    for att in message.attachments:
        ext = os.path.splitext(att.filename)[1].lower()
        is_img = (att.content_type or "").startswith("image/") or ext in IMAGE_EXT
        if att.size > MAX_UPLOAD:
            await message.channel.send(f"{att.filename} kegedean (maks 20 MB).")
            continue
        try:
            if is_img:
                images.append(await asyncio.to_thread(prep_image, await att.read()))
            elif ext in SUPPORTED_DOCS:
                safe = re.sub(r"[^\w.\-]", "_", att.filename)
                path = os.path.join(UPLOAD_DIR, f"{int(time.time())}_{safe}")
                with open(path, "wb") as f:
                    f.write(await att.read())
                async with message.channel.typing():
                    msg = await asyncio.to_thread(ingest_via_brain, path, att.filename)
                await message.channel.send(msg)
            else:
                await message.channel.send(f"{att.filename}: format ini belum didukung.")
        except Exception as e:
            await message.channel.send(f"gagal proses {att.filename}: {e}")
    return images


def split_message(text, limit=1900):
    return [text[i:i + limit] for i in range(0, len(text), limit)]


async def play_file(vc, path):
    done = asyncio.Event()
    loop = asyncio.get_running_loop()

    def after(err):
        if err:
            print(f"[VC after error: {err}]")
        loop.call_soon_threadsafe(done.set)

    try:
        vc.play(discord.FFmpegPCMAudio(path, options="-vn"), after=after)
        await done.wait()
    except Exception as e:
        print(f"[VC play error: {e}]")
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


# kalo ganggu, ganti si MIN_CHUNK_CHARS ke 15-20
MIN_CHUNK_CHARS = 25


def merge_short(sentences, min_len=MIN_CHUNK_CHARS):
    out, buf = [], ""
    for s in sentences:
        buf = f"{buf} {s}".strip()
        if len(buf) >= min_len:
            out.append(buf)
            buf = ""
    if buf:
        if out and len(buf) < 10:
            out[-1] += " " + buf
        else:
            out.append(buf)
    return out


async def speak_in_vc(vc, text):
    sentences = merge_short([s.strip() for s in SENTENCE_END.split(text) if s.strip()])
    q = asyncio.Queue()

    async def producer():
        for s in sentences:
            path = None
            try:
                path = await asyncio.to_thread(synth_file, s)
            except asyncio.CancelledError:
                if path:
                    try:
                        os.remove(path)
                    except OSError:
                        pass
                raise
            except Exception as e:
                print(f"[TTS error: {e}]")
                path = None
            await q.put(path)
        await q.put("DONE")

    prod = asyncio.create_task(producer())
    try:
        while True:
            path = await q.get()
            if path == "DONE":
                break
            if path and vc.is_connected():
                await play_file(vc, path)
            elif path:
                try:
                    os.remove(path)
                except OSError:
                    pass
        await prod
    finally:
        if not prod.done():
            prod.cancel()
            try:
                await prod
            except asyncio.CancelledError:
                pass
        while not q.empty():           # bersihin file suara yang belum sempat diputar
            leftover = q.get_nowait()
            if leftover and leftover != "DONE":
                try:
                    os.remove(leftover)
                except OSError:
                    pass


async def speak_reply(vc, text, show_overlay=False):
    mic.state = "speaking"
    if show_overlay:
        await push_state(status="speaking", text=text)
    async with speak_lock:
        try:
            await speak_in_vc(vc, text)
        finally:
            if show_overlay:
                await push_state(status="idle")


async def speak_only(vc, text, show_overlay=False):
    """Buat balasan dari chat teks: ngomong di VC, bisa diinterupsi juga."""
    try:
        await speak_reply(vc, text, show_overlay=show_overlay)
    finally:
        finish_turn()


async def stream_and_speak(vc, text_channel, text, user_id="owner", user_name="", images=None,
                           prefix="", show_overlay=False, game_context="", screen_context=""):
    """Streaming dari /chat_stream: langsung sintesis & putar kalimat pertama sambil LLM masih ngetik."""
    loop = asyncio.get_running_loop()
    sentence_q = asyncio.Queue()
    audio_q = asyncio.Queue()
    cancel_event = threading.Event()
    reply_box = {"text": "", "error": None}
    stream_done = asyncio.Event()

    def reader_worker():
        buf = ""
        pending = ""
        full = ""
        try:
            with requests.post(
                STREAM_URL,
                json={"text": text, "source": "discord", "speak": False,
                      "user_id": user_id, "user_name": user_name, "images": images or [],
                      "show_overlay": show_overlay, "game_context": game_context,
                      "screen_context": screen_context},
                stream=True,
                timeout=600,
            ) as r:
                r.raise_for_status()
                r.encoding = "utf-8"
                for piece in r.iter_content(chunk_size=None, decode_unicode=True):
                    if cancel_event.is_set():
                        break
                    if not piece:
                        continue
                    full += piece
                    buf += piece
                    parts = SENTENCE_END.split(buf)
                    for sent in parts[:-1]:
                        s = sent.strip()
                        if not s:
                            continue
                        pending = f"{pending} {s}".strip()
                        if len(pending) >= MIN_CHUNK_CHARS:
                            loop.call_soon_threadsafe(sentence_q.put_nowait, pending)
                            pending = ""
                    buf = parts[-1]
            if not cancel_event.is_set():
                tail = f"{pending} {buf}".strip()
                if tail:
                    loop.call_soon_threadsafe(sentence_q.put_nowait, tail)
            reply_box["text"] = full.strip()
        except Exception as e:
            reply_box["error"] = e
        finally:
            loop.call_soon_threadsafe(sentence_q.put_nowait, "DONE")
            loop.call_soon_threadsafe(stream_done.set)

    async def tts_producer():
        while True:
            chunk = await sentence_q.get()
            if chunk == "DONE":
                await audio_q.put("DONE")
                break
            path = None
            try:
                path = await asyncio.to_thread(synth_file, chunk)
            except asyncio.CancelledError:
                if path:
                    try:
                        os.remove(path)
                    except OSError:
                        pass
                raise
            except Exception as e:
                print(f"[TTS error: {e}]")
                path = None
            await audio_q.put(path)

    async def text_sender():
        await stream_done.wait()
        if cancel_event.is_set():
            return
        if reply_box["error"] is not None:
            raise reply_box["error"]
        reply = reply_box["text"]
        if not reply:
            return
        if show_overlay:
            await push_state(text=reply)
        msg = f"{prefix}{reply}" if prefix else reply
        if text_channel is not None:
            for part in split_message(msg):
                if part.strip():
                    await text_channel.send(part)

    reader_task = asyncio.create_task(asyncio.to_thread(reader_worker))
    prod_task = None
    sender_task = asyncio.create_task(text_sender())
    try:
        async with speak_lock:
            prod_task = asyncio.create_task(tts_producer())
            mic.state = "speaking"
            if show_overlay:
                await push_state(status="speaking")
            while True:
                path = await audio_q.get()
                if path == "DONE":
                    break
                if path and vc.is_connected():
                    await play_file(vc, path)
                elif path:
                    try:
                        os.remove(path)
                    except OSError:
                        pass
            await prod_task
        await sender_task
        await reader_task
    finally:
        cancel_event.set()
        for t in (prod_task, sender_task, reader_task):
            if t and not t.done():
                t.cancel()
                try:
                    await t
                except (asyncio.CancelledError, Exception):
                    pass
        while not audio_q.empty():
            leftover = audio_q.get_nowait()
            if leftover and leftover != "DONE":
                try:
                    os.remove(leftover)
                except OSError:
                    pass
        if show_overlay:
            await push_state(status="idle")


# ---------------- ALUR SUARA ----------------
async def handle_utterance(vc, text_channel, uid, display_name, audio):
    mic.state = "thinking"
    try:
        from holo.ears import _transcribe

        text = (await asyncio.to_thread(_transcribe, audio)).strip()
        if len(text) < 2 or text.strip(".,!? ").lower() in HALLUCINATIONS:
            return
        print(f"[STT:{display_name}] {text}")
        is_owner = uid == OWNER_ID
        if is_owner:
            touch()
            await text_channel.send(f"you said: {text}")
            timer_reply = timer.handle(text)
            if timer_reply:
                await text_channel.send(timer_reply)
                if vc.is_connected():
                    await speak_reply(vc, timer_reply, show_overlay=False)
                return
            await stream_and_speak(
                vc, text_channel, text, user_id="owner",
                show_overlay=not _friends_in_vc(vc),
                game_context=_osu_game_context(),
                screen_context=_screen_context(),
            )
        else:
            await text_channel.send(f"{display_name} said: {text}")
            await stream_and_speak(vc, text_channel, text, user_id=str(uid), user_name=display_name,
                                   show_overlay=False)
    except Exception as e:
        print(f"[voice turn error: {e}]")
        try:
            await text_channel.send(f"(otaknya lagi nggak nyambung: {e})")
        except Exception:
            pass
    finally:
        finish_turn()


async def interrupt(vc):
    """Hentiin Holo di tengah kalimat."""
    print("[interrupt]")
    mic.interrupted = True
    if vc.is_playing():
        vc.stop()
    if turn_task and not turn_task.done():
        turn_task.cancel()
        await asyncio.wait([turn_task])


async def listen_loop(guild, text_channel):
    global turn_task
    while True:
        await asyncio.sleep(0.1)
        vc = guild.voice_client
        if not vc or not vc.is_connected():
            continue

        if turn_task and not turn_task.done():
            if BARGE_IN and mic.state == "speaking" and await asyncio.to_thread(barge_in_detected):
                await interrupt(vc)
            continue

        utt = await asyncio.to_thread(take_utterance)
        if utt is not None:
            uid, display_name, audio = utt
            turn_task = asyncio.create_task(handle_utterance(vc, text_channel, uid, display_name, audio))


# ---------------- VOICE CHANNEL ----------------
async def join_voice(message):
    global listener_task, active_channel
    if message.guild is None:
        await message.channel.send("perintah ini cuma bisa dipakai di server.")
        return
    voice = message.author.voice
    if not voice or not voice.channel:
        await message.channel.send("masuk ke voice channel dulu ya.")
        return
    try:
        active_channel = message.channel
        # Preload Whisper saat join biar nggak memperlambat startup mode text
        await asyncio.to_thread(lambda: __import__("holo.ears"))
        vc = message.guild.voice_client
        if vc:
            await vc.move_to(voice.channel)
        else:
            vc = await voice.channel.connect(cls=voice_recv.VoiceRecvClient)

        if not hasattr(vc, "listen"):
            await message.channel.send("aku udah di VC tapi bukan mode dengerin, ketik !leave dulu terus !join lagi.")
            return

        if not vc.is_listening():
            vc.listen(voice_recv.BasicSink(on_audio))

        mic.reset()
        if listener_task and not listener_task.done():
            listener_task.cancel()
        listener_task = asyncio.create_task(listen_loop(message.guild, message.channel))
        await message.channel.send("Okay, I'm in.")
    except Exception as e:
        await message.channel.send(f"gagal masuk voice: {e}")


async def leave_voice(message):
    global listener_task
    if turn_task and not turn_task.done():
        turn_task.cancel()
    mic.state = "idle"
    vc = message.guild.voice_client if message.guild else None
    if listener_task and not listener_task.done():
        listener_task.cancel()
    if vc:
        try:
            if hasattr(vc, "stop_listening"):
                vc.stop_listening()
        except Exception:
            pass
        await vc.disconnect()
        await message.channel.send("bye byee")
    else:
        await message.channel.send("aku lagi nggak ada di voice channel.")


def _load_opus():
    if discord.opus.is_loaded():
        return
    candidates = [
        os.path.join(os.path.dirname(discord.__file__), "bin", "libopus-0.x64.dll"),
        "/opt/homebrew/lib/libopus.dylib",
        "/usr/local/lib/libopus.dylib",
        "libopus.0.dylib",
        "libopus.so.0",
    ]
    for lib in candidates:
        try:
            discord.opus.load_opus(lib)
            if discord.opus.is_loaded():
                return
        except OSError:
            continue


async def _send_proactive(reply, target_channel=None, dm_only=False, show_overlay=False):
    global turn_task
    ch = None if dm_only else (target_channel or active_channel)
    if ch is not None:
        for part in split_message(reply):
            if part.strip():
                await ch.send(part)
    elif OWNER_ID:
        user = client.get_user(OWNER_ID) or await client.fetch_user(OWNER_ID)
        for part in split_message(reply):
            if part.strip():
                await user.send(part)

    vc = next((g.voice_client for g in client.guilds
               if g.voice_client and g.voice_client.is_connected()), None)
    if vc and not (dm_only and _friends_in_vc(vc)) and not (turn_task and not turn_task.done()):
        turn_task = asyncio.create_task(speak_only(vc, reply, show_overlay=show_overlay))


async def reminder_loop():
    global turn_task
    await client.wait_until_ready()
    while not client.is_closed():
        try:
            items = await asyncio.to_thread(reminders_to_send)
            if items and OWNER_ID:
                text = reminder_text(items)
                user = client.get_user(OWNER_ID) or await client.fetch_user(OWNER_ID)
                await user.send(text)
                await asyncio.to_thread(mark_reminded, [i[2] for i in items])
                print(f"[reminder] {text}")

                # kalau lagi di VC sendirian dan Holo nggak lagi ngomong, ingetin lewat suara juga
                if turn_task is None or turn_task.done():
                    for g in client.guilds:
                        vc = g.voice_client
                        if vc and vc.is_connected() and not _friends_in_vc(vc):
                            turn_task = asyncio.create_task(speak_only(vc, text, show_overlay=False))
                            break
        except Exception as e:
            print(f"[reminder error: {e}]")
        await asyncio.sleep(REMIND_CHECK_SEC)


# Slash command /holo: bisa dipakai di DM walaupun nggak satu server (lewat User Install)
@tree.command(name="holo", description="Ngobrol sama Holo")
@app_commands.describe(pesan="Pesan buat Holo")
@app_commands.allowed_installs(guilds=True, users=True)
@app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
async def holo_command(interaction: discord.Interaction, pesan: str):
    user = interaction.user
    if user.id not in ALLOWED:
        await interaction.response.send_message("maaf, kamu belum ada di daftar.", ephemeral=True)
        return

    # owner di server / DM orang lain: balasan cuma kelihatan sama owner (jadwal dll. privat)
    private = user.id == OWNER_ID and not interaction.context.dm_channel
    await interaction.response.defer(thinking=True, ephemeral=private)    # LLM bisa lebih dari 3 detik
    try:
        if user.id == OWNER_ID:
            text = "/" + pesan[1:] if pesan.startswith("!") else pesan
            reply = await asyncio.to_thread(ask_brain, text)
        else:
            reply = await asyncio.to_thread(ask_brain, pesan, str(user.id), user.display_name)
    except Exception as e:
        await interaction.followup.send(f"(otaknya lagi nggak nyambung: {e})", ephemeral=private)
        return

    for part in split_message(reply or "..."):
        if part.strip():
            await interaction.followup.send(part, ephemeral=private)


async def timer_loop():
    global turn_task
    await client.wait_until_ready()
    while not client.is_closed():
        await asyncio.sleep(1)
        try:
            for item in timer.pop_due():
                text = f"Waktunya! {item['label']}"
                user = client.get_user(OWNER_ID) or await client.fetch_user(OWNER_ID)
                await user.send(f"<@{OWNER_ID}> {text}")
                vc = next((g.voice_client for g in client.guilds
                           if g.voice_client and g.voice_client.is_connected()), None)
                if vc and not _friends_in_vc(vc):
                    if turn_task and not turn_task.done():
                        await asyncio.wait([turn_task])      # tunggu Holo selesai ngomong
                    turn_task = asyncio.create_task(speak_only(vc, text, show_overlay=False))
        except Exception as e:
            print(f"[timer error: {e}]")


def ask_idle(kind="idle", images=None, text=""):
    r = requests.post(IDLE_URL, json={"kind": kind, "images": images or [], "text": text}, timeout=600)
    r.raise_for_status()
    return r.json()["reply"]


def ask_idle_full(kind="idle", images=None, text=""):
    r = requests.post(IDLE_URL, json={"kind": kind, "images": images or [], "text": text}, timeout=600)
    r.raise_for_status()
    return r.json()


async def idle_loop():
    """Ngomong duluan SEKALI kalau owner lama diem, baru boleh lagi setelah owner aktif."""
    global idle_done
    await client.wait_until_ready()
    while not client.is_closed():
        await asyncio.sleep(10)
        if idle_done or time.monotonic() - last_activity < IDLE_MINUTES * 60:
            continue
        if osu_watcher and osu_watcher.playing:       # lagi main osu!: jangan ngajak ngobrol
            continue
        if turn_task and not turn_task.done():
            continue
        idle_done = True
        started = last_activity
        try:
            reply = await asyncio.to_thread(ask_idle, "idle")
            if not reply or last_activity != started:       # owner keburu ngomong: batal
                continue
            await _send_proactive(reply, dm_only=True, show_overlay=False)
        except Exception as e:
            print(f"[idle error: {e}]")


async def watch_loop():
    """Nonton layar berkala kalau !watch on aktif."""
    global last_watch
    await client.wait_until_ready()
    while not client.is_closed():
        await asyncio.sleep(5)
        if not watch_enabled or time.monotonic() - last_watch < watch_interval_sec:
            continue
        if turn_task and not turn_task.done():
            continue
        last_watch = time.monotonic()
        try:
            img = await asyncio.to_thread(grab_screen)
            data = await asyncio.to_thread(ask_idle_full, "watch", [img], _screen_context())
            reply = data.get("reply", "")
            if screen_eye and data.get("screen_desc"):
                screen_eye.record_vision("", data["screen_desc"])
            if reply:
                await _send_proactive(reply, show_overlay=True)
        except Exception as e:
            print(f"[watch error: {e}]")


async def eye_loop():
    """Terima event perubahan layar dari ScreenEye (1 detik) dan komentari kalau senggang."""
    await client.wait_until_ready()
    while not client.is_closed():
        ts, title, img = await eye_q.get()
        if not screen_eye or not screen_eye.vision_auto:
            continue
        if time.monotonic() - ts > 15 or _busy() or games.active():
            continue
        if osu_watcher and osu_watcher.playing:
            continue
        try:
            data = await asyncio.to_thread(ask_idle_full, "watch", [img], _screen_context())
            reply = data.get("reply", "")
            if data.get("screen_desc"):
                screen_eye.record_vision(title, data["screen_desc"])
            if reply:
                await _send_proactive(reply, show_overlay=True)
        except Exception as e:
            print(f"[eye error: {e}]")


async def _osu_say(reply):
    global turn_task
    vc = next((g.voice_client for g in client.guilds
               if g.voice_client and g.voice_client.is_connected()), None)
    if vc:
        if not (turn_task and not turn_task.done()):
            turn_task = asyncio.create_task(speak_only(vc, reply, show_overlay=True))
    elif active_channel is not None:
        await active_channel.send(reply)


def _busy():
    return bool(turn_task and not turn_task.done()) or mic.state != "idle"


async def osu_loop():
    """Terima event dari tosu, komentarin kalau Holo lagi senggang."""
    await client.wait_until_ready()
    while not client.is_closed():
        ts, kind, text = await osu_q.get()
        if not osu_enabled:
            continue
        important = kind in ("start", "result")
        if not important and time.monotonic() - ts > OSU_STALE_SEC:
            continue
        waited = 0.0
        while _busy() and important and waited < 30:      # start/result boleh nunggu, sisanya dibuang
            await asyncio.sleep(0.5)
            waited += 0.5
        if _busy():
            continue
        try:
            reply = await asyncio.to_thread(ask_idle, "osu", None, text)
            if reply:
                await _osu_say(reply)
        except Exception as e:
            print(f"[osu error: {e}]")


async def yap_loop():
    """Mode cerewet spontan di VC/stream (!yap on): nyeletuk tiap yap_interval_sec saat hening."""
    global last_activity
    await client.wait_until_ready()
    while not client.is_closed():
        await asyncio.sleep(3)
        if not yap_enabled or _busy() or games.active():
            continue
        if osu_watcher and osu_watcher.playing:
            continue
        if time.monotonic() - last_activity < yap_interval_sec:
            continue
        last_activity = time.monotonic()
        try:
            reply = await asyncio.to_thread(ask_idle, "yap")
            if reply:
                await _send_proactive(reply, show_overlay=True)
        except Exception as e:
            print(f"[yap error: {e}]")


async def twitch_loop():
    """Baca chat Twitch secara berkala saat Holo lagi senggang."""
    global turn_task
    await client.wait_until_ready()
    while not client.is_closed():
        await asyncio.sleep(max(3, TWITCH_POLL_SEC))
        if not twitch_reader:
            continue
        if (turn_task and not turn_task.done()) or mic.state != "idle":
            continue
        picked = twitch_reader.pop_best(BOT_NAME)
        if not picked:
            continue
        chatter, msg = picked
        try:
            vc = next((g.voice_client for g in client.guilds
                       if g.voice_client and g.voice_client.is_connected()), None)
            prefix = f"**[Twitch] {chatter}:** {msg}\n"
            if vc:
                turn_task = asyncio.create_task(
                    stream_and_speak(vc, active_channel, msg, user_id="twitch_chat",
                                     user_name=chatter, prefix=prefix, show_overlay=True)
                )
            elif active_channel is not None:
                reply = await asyncio.to_thread(ask_brain, msg, "twitch_chat", chatter)
                if reply:
                    for part in split_message(prefix + reply):
                        if part.strip():
                            await active_channel.send(part)
        except Exception as e:
            print(f"[twitch loop error: {e}]")


async def _is_reply_to_bot(message):
    ref = message.reference
    if not ref:
        return False
    if ref.resolved is not None:
        return getattr(ref.resolved, "author", None) == client.user
    try:
        target = await message.channel.fetch_message(ref.message_id)
        return target.author == client.user
    except Exception:
        return False


def _ensure_eye(vision_auto=False, cooldown=None):
    global screen_eye, eye_task
    if screen_eye is None:
        loop = asyncio.get_running_loop()
        screen_eye = ScreenEye(
            on_event=lambda title, img: loop.call_soon_threadsafe(
                eye_q.put_nowait, (time.monotonic(), title, img))
        )
    screen_eye.configure(enabled=True, vision_auto=vision_auto, cooldown_sec=cooldown)
    if eye_task is None or eye_task.done():
        eye_task = asyncio.create_task(eye_loop())


def _ensure_osu_started():
    global osu_watcher, osu_task
    if osu_watcher is None:
        loop = asyncio.get_running_loop()
        osu_watcher = OsuWatcher(
            lambda kind, text: loop.call_soon_threadsafe(
                osu_q.put_nowait, (time.monotonic(), kind, text)))
        osu_watcher.start()
    if osu_task is None or osu_task.done():
        osu_task = asyncio.create_task(osu_loop())


@client.event
async def on_ready():
    global reminder_task, timer_task, idle_task, watch_task, yap_task, twitch_task, twitch_reader
    _load_opus()
    try:
        await tree.sync()
    except Exception as e:
        print(f"[slash sync error: {e}]")
    print(f"Logged in as {client.user}")
    print("opus loaded:", discord.opus.is_loaded())
    if reminder_task is None or reminder_task.done():
        reminder_task = asyncio.create_task(reminder_loop())
    if timer_task is None or timer_task.done():
        timer_task = asyncio.create_task(timer_loop())
    if IDLE_MINUTES > 0 and (idle_task is None or idle_task.done()):
        idle_task = asyncio.create_task(idle_loop())
    if watch_task is None or watch_task.done():
        watch_task = asyncio.create_task(watch_loop())
    if yap_task is None or yap_task.done():
        yap_task = asyncio.create_task(yap_loop())
    if TWITCH_CHANNEL:
        if twitch_reader is None:
            twitch_reader = TwitchChatReader(TWITCH_CHANNEL)
            twitch_reader.start()
        if twitch_task is None or twitch_task.done():
            twitch_task = asyncio.create_task(twitch_loop())
    if OSU_ON:
        _ensure_osu_started()
        print("[osu] komentator nyala, nunggu tosu...")
    if EYE_ON:
        _ensure_eye(vision_auto=False)
        print("[eye] pemantau layar pasif 1 detik nyala.")


@client.event
async def on_message(message):
    global turn_task, active_channel, watch_enabled, watch_interval_sec, last_watch, osu_enabled
    global yap_enabled, yap_interval_sec
    if message.author.bot or message.author.id not in ALLOWED:
        return

    text = message.content.strip()
    if not text and not message.attachments:
        return

    is_owner = message.author.id == OWNER_ID

    # temen: DM = selalu bales, server = kalau lagi main mini-game di channel ini, atau di-mention / disebut namanya / di-reply
    if not is_owner:
        if games.active(message.channel.id) and not text.startswith("!"):
            reply = await asyncio.to_thread(games.handle_turn, message.author.display_name, text)
            if reply:
                await _send_proactive(reply, target_channel=message.channel, show_overlay=True)
                return
        in_dm = message.guild is None
        mentioned = client.user in message.mentions
        named = bool(NAME_RE.search(text))
        replied = await _is_reply_to_bot(message)
        if not (in_dm or mentioned or named or replied):
            return
        text = re.sub(rf"<@!?{client.user.id}>", "", text).strip()
        if not text:
            return
        try:
            async with message.channel.typing():
                reply = await asyncio.to_thread(
                    ask_brain, text, str(message.author.id), message.author.display_name)
        except Exception as e:
            await message.channel.send(f"(otaknya lagi nggak nyambung: {e})")
            return
        for part in split_message(reply):
            if part.strip():
                await message.channel.send(part)
        return

    if message.guild is not None:
        active_channel = message.channel

    images = await handle_attachments(message)
    if not text:
        if not images:
            return
        text = DEFAULT_IMAGE_TEXT

    # ---- owner ----
    touch()
    low = text.lower()
    if low == "!join":
        await join_voice(message)
        return
    if low == "!leave":
        await leave_voice(message)
        return
    if low == "!beep":
        vc = message.guild.voice_client if message.guild else None
        if vc and vc.is_connected():
            if vc.is_playing():
                vc.stop()
            vc.play(discord.FFmpegPCMAudio("sine=frequency=440:duration=3", before_options="-f lavfi"))
        return

    if low == "!watch" or low.startswith("!watch "):
        parts = low.split()
        if len(parts) == 1:
            try:
                async with message.channel.typing():
                    img = await asyncio.to_thread(grab_screen)
                    data = await asyncio.to_thread(ask_idle_full, "watch", [img], _screen_context())
                    reply = data.get("reply", "")
                    if screen_eye and data.get("screen_desc"):
                        screen_eye.record_vision("", data["screen_desc"])
            except Exception as e:
                await message.channel.send(f"(gagal lihat layar: {e})")
                return
            if reply:
                await _send_proactive(reply, target_channel=message.channel, show_overlay=True)
            else:
                await message.channel.send("(lagi mode study atau nggak ada komentar.)")
            return
        if parts[1] == "on":
            mins = WATCH_MINUTES
            if len(parts) >= 3 and parts[2].isdigit():
                mins = max(1, int(parts[2]))
            watch_interval_sec = mins * 60
            watch_enabled = True
            last_watch = time.monotonic()
            await message.channel.send(f"siap, aku ikut nonton layar tiap {mins} menit.")
            return
        if parts[1] == "live":
            cd = None
            if len(parts) >= 3 and parts[2].isdigit():
                cd = int(parts[2])
            _ensure_eye(vision_auto=True, cooldown=cd)
            await message.channel.send(
                f"siap, mata 1 detik aktif + komentar otomatis pas layar berubah (cooldown {screen_eye.cooldown_sec}s)."
            )
            return
        if parts[1] in ("eye", "passive"):
            _ensure_eye(vision_auto=False)
            await message.channel.send("siap, pantau window & layar tiap 1 detik secara pasif (nggak nyela kecuali ditanya).")
            return
        if parts[1] == "status":
            st = screen_eye.status_text() if screen_eye else "screen eye: off"
            await message.channel.send(st)
            return
        if parts[1] == "off":
            watch_enabled = False
            if screen_eye:
                screen_eye.stop()
            await message.channel.send("ok, semua mode nonton layar dimatiin.")
            return
        await message.channel.send("contoh: `!watch`, `!watch live [detik]`, `!watch eye`, `!watch on [menit]`, `!watch status`, `!watch off`")
        return

    if low == "!osu" or low.startswith("!osu "):
        parts = low.split()
        if len(parts) == 1:
            ctx = osu_watcher.context() if osu_watcher else ""
            try:
                async with message.channel.typing():
                    if ctx:
                        reply = await asyncio.to_thread(ask_idle, "osu", None, ctx)
                    else:
                        img = await asyncio.to_thread(grab_screen)
                        reply = await asyncio.to_thread(ask_idle, "watch", [img])
            except Exception as e:
                await message.channel.send(f"(gagal lihat osu: {e})")
                return
            if reply:
                await _send_proactive(reply, target_channel=message.channel, show_overlay=True)
            else:
                await message.channel.send("(lagi mode study atau nggak ada komentar.)")
            return
        if parts[1] == "on":
            osu_enabled = True
            _ensure_osu_started()
            await message.channel.send("komentar osu! nyala.")
            return
        if parts[1] == "off":
            osu_enabled = False
            await message.channel.send("komentar osu! mati.")
            return
        if parts[1] == "status":
            st = osu_watcher.status_text() if osu_watcher else "komentator osu! belum dinyalain (!osu on)."
            await message.channel.send(st)
            return
        await message.channel.send("contoh: `!osu`, `!osu on`, `!osu off`, `!osu status`")
        return

    if low == "!yap" or low.startswith("!yap "):
        parts = low.split()
        if len(parts) >= 2 and parts[1] == "on":
            sec = YAP_SECONDS
            if len(parts) >= 3 and parts[2].isdigit():
                sec = max(15, int(parts[2]))
            yap_interval_sec = sec
            yap_enabled = True
            touch()
            await message.channel.send(f"yap mode ON (nyeletuk tiap {sec} detik kalau hening).")
            return
        if len(parts) >= 2 and parts[1] == "off":
            yap_enabled = False
            await message.channel.send("yap mode OFF.")
            return
        await message.channel.send(f"yap mode sekarang {'ON' if yap_enabled else 'OFF'}. contoh: `!yap on 45` / `!yap off`")
        return

    if low == "!play" or low.startswith("!play "):
        arg = text[5:].strip() or "help"
        reply = await asyncio.to_thread(games.start, arg, message.channel.id)
        await _send_proactive(reply, target_channel=message.channel, show_overlay=True)
        return

    if games.active(message.channel.id) and not text.startswith("!") and not images:
        reply = await asyncio.to_thread(games.handle_turn, message.author.display_name, text)
        if reply:
            await _send_proactive(reply, target_channel=message.channel, show_overlay=True)
            return

    PRIVATE_CMDS = ("!add", "!list", "!done", "!docs", "!deldoc", "!timers", "!cancel")
    is_private_cmd = any(low == c or low.startswith(c + " ") for c in PRIVATE_CMDS)
    in_server = message.guild is not None
    maybe_schedule = (
        low.strip(".,!? ") in ("y", "ya", "iya", "yes", "yep", "ok", "oke", "gas", "n", "no", "nggak", "ngga", "gak", "ga", "batal", "jangan")
        or any(w in low for w in ("jadwal", "ingetin", "ingatkan", "tambah", "remind", "schedule",
                                  "deadline", "ulangan", "ujian", "uts", "uas", "kuis", "quiz",
                                  "tugas", "exam", "kumpul"))
    )

    async def _send_owner_reply(content, force_dm=False):
        dest = message.author if (force_dm and in_server) else message.channel
        for part in split_message(content):
            if part.strip():
                await dest.send(part)
        if force_dm and in_server:
            try:
                await message.add_reaction("🔒")
            except Exception:
                pass

    timer_reply = timer.handle(text) if not images else None
    if timer_reply:
        await _send_owner_reply(timer_reply, force_dm=is_private_cmd)
        return

    if text.startswith("!"):
        text = "/" + text[1:]

    vc = message.guild.voice_client if message.guild else None
    if (vc and vc.is_connected() and not text.startswith("/")
            and not (in_server and _friends_in_vc(vc) and maybe_schedule)
            and not (turn_task and not turn_task.done())):
        turn_task = asyncio.create_task(
            stream_and_speak(vc, message.channel, text, images=images,
                             show_overlay=not _friends_in_vc(vc),
                             game_context=_osu_game_context(),
                             screen_context=_screen_context())
        )
        return

    try:
        async with message.channel.typing():
            reply = await asyncio.to_thread(
                ask_brain, text, images=images,
                show_overlay=(in_server and not text.startswith("/")),
                game_context=_osu_game_context(),
                screen_context=_screen_context(),
            )
    except Exception as e:
        await message.channel.send(f"(otaknya lagi nggak nyambung: {e})")
        return

    sched_reply = reply.startswith(("Tambah ke jadwal?", "sip, ditambah:", "oke, nggak jadi ditambah.",
                                    "gagal nyimpen jadwalnya"))
    await _send_owner_reply(reply, force_dm=(is_private_cmd or sched_reply))


def main():
    if not TOKEN:
        raise SystemExit("DISCORD_TOKEN belum diisi di file .env!")
    if not OWNER_ID:
        print("[warning] DISCORD_OWNER_ID belum diisi di .env — bot tidak akan merespons owner.")
    client.run(TOKEN)


if __name__ == "__main__":
    main()