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
from holo.config import env_int, env_int_set
from holo.ears import _transcribe
from holo.voice import synth_file
from holo.schedule import reminders_to_send, mark_reminded, reminder_text
from holo.tools import prep_image, SUPPORTED_DOCS, UPLOAD_DIR


TOKEN = os.environ.get("DISCORD_TOKEN", "").strip()
OWNER_ID = env_int("DISCORD_OWNER_ID", 0)
BRAIN_URL = os.environ.get("BRAIN_URL", "http://127.0.0.1:8000/chat")
SENTENCE_END = re.compile(r"(?<=[.!?。！？])\s*")

INGEST_URL = BRAIN_URL.removesuffix("/chat") + "/ingest"
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
IDLE_URL = BRAIN_URL.removesuffix("/chat") + "/idle"
IDLE_MINUTES = env_int("IDLE_MINUTES", 15)      # 0 = matiin idle chatter
DEFAULT_IMAGE_TEXT = "Tolong lihat gambar ini dan jelasin."
MAX_UPLOAD = 20 * 1024 * 1024

# ID Discord temen yang boleh ngobrol sama Holo (diisi di .env: DISCORD_FRIEND_IDS=123,456)
FRIEND_IDS = env_int_set("DISCORD_FRIEND_IDS")
ALLOWED = ({OWNER_ID} if OWNER_ID else set()) | FRIEND_IDS

# Kata pemicu di server. \b = batas kata, jadi "hologram" nggak ikut kepancing.
NAME_RE = re.compile(r"\bholo+\b", re.IGNORECASE)

# ---------------- HEARING ----------------
SILENCE_SEC = 0.9      # diem segini lama = lo dianggap selesai ngomong
MAX_SEC = 30           # batas durasi satu ucapan
VAD = VadOptions(
    threshold=0.5,                 # naikin (0.6-0.7) kalau noise masih kebaca, turunin kalau suara pelan kelewat
    min_speech_duration_ms=200,    # lebih pendek dari ini dianggap bukan ngomong
    min_silence_duration_ms=300,
    speech_pad_ms=0,
)
MUTE_TAIL = 0.6        # tetap bisu sebentar setelah bot selesai ngomong
BARGE_IN = True        # True = lo bisa motong omongan bot. Matiin kalau pakai speaker (suara bot bisa kedengeran mic)
BARGE_SEC = 0.4        # lo harus ngomong segini lama dulu baru bot berhenti (biar batuk/klik nggak ngeganggu) kalo error, ganti ke 0.6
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
last_activity = 0.0      # kapan owner terakhir ngomong / ngetik
idle_done = True         # True = jangan ngomong duluan sampai owner aktif lagi


def touch():
    global last_activity, idle_done
    last_activity = time.monotonic()
    idle_done = False


# ---------------- STATE MIC ----------------
class Mic:
    def __init__(self):
        self.lock = threading.Lock()
        self.state = "idle"        # idle | thinking (audio dibuang) | speaking (audio dipantau buat interrupt)
        self.interrupted = False
        self.mute_until = 0.0
        self.reset()

    def reset(self):
        with self.lock:
            self.chunks = []
            self.last_packet = 0.0

mic = Mic()

def finish_turn():
    """Dipanggil tiap giliran selesai. Kalau diinterupsi, audio lo dibiarkan biar jadi giliran berikutnya."""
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
    if not user or user.id != OWNER_ID:
        return
    if mic.state == "thinking" or time.monotonic() < mic.mute_until:
        return

    chunk = pcm_to_16k(data.pcm)
    with mic.lock:
        mic.chunks.append(chunk)
        mic.last_packet = time.monotonic()


def take_utterance():
    """Kalau lo udah selesai ngomong, kembalikan audionya (numpy 16k mono), kalau belum None."""
    with mic.lock:
        chunks = list(mic.chunks)
        last_packet = mic.last_packet
    if not chunks:
        return None

    audio = np.concatenate(chunks)
    speech = get_speech_timestamps(audio, VAD)

    if not speech:
        with mic.lock:
            del mic.chunks[:-50]   # cuma noise: sisain ~1 detik terakhir biar awal kata nggak kepotong
        return None

    # diem = ekor audio tanpa suara + waktu sejak paket terakhir (Discord berhenti kirim kalau hening)
    silence = (len(audio) - speech[-1]["end"]) / 16000 + (time.monotonic() - last_packet)
    if silence < SILENCE_SEC and len(audio) / 16000 < MAX_SEC:
        return None
    mic.reset()
    return audio


def barge_in_detected():
    """True kalau lo udah ngomong >= BARGE_SEC selagi bot ngomong."""
    with mic.lock:
        chunks = list(mic.chunks)
    if not chunks:
        return False
    audio = np.concatenate(chunks)
    speech = get_speech_timestamps(audio, VAD)
    voiced = sum(t["end"] - t["start"] for t in speech) / 16000
    if voiced >= BARGE_SEC:
        return True
    with mic.lock:
        if len(mic.chunks) > 250:      # ~5 detik tanpa ngomong beneran: buang yang lama
            del mic.chunks[:-100]
    return False


# ---------------- BRAIN ----------------
def ask_brain(text, user_id="owner", user_name="", images=None):
     r = requests.post(BRAIN_URL, json={"text": text, "source": "discord", "speak": False,
                                       "user_id": user_id, "user_name": user_name,
                                       "images": images or []}, timeout=600)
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


async def speak_reply(vc, text):
    mic.state = "speaking"
    async with speak_lock:
        await speak_in_vc(vc, text)


async def speak_only(vc, text):
    """Buat balasan dari chat teks: ngomong di VC, bisa diinterupsi juga."""
    try:
        await speak_reply(vc, text)
    finally:
        finish_turn()


# ---------------- ALUR SUARA ----------------
async def handle_utterance(vc, text_channel, audio):
    mic.state = "thinking"
    try:
        text = (await asyncio.to_thread(_transcribe, audio)).strip()
        if len(text) < 2 or text.strip(".,!? ").lower() in HALLUCINATIONS:
            return
        print(f"[STT] {text}")
        touch()
        await text_channel.send(f"you said: {text}")

        reply = timer.handle(text) or await asyncio.to_thread(ask_brain, text)
        for part in split_message(reply):
            if part.strip():
                await text_channel.send(part)

        if vc.is_connected() and reply.strip():
            await speak_reply(vc, reply)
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

        audio = await asyncio.to_thread(take_utterance)
        if audio is not None:
            turn_task = asyncio.create_task(handle_utterance(vc, text_channel, audio))


# ---------------- VOICE CHANNEL ----------------
async def join_voice(message):
    global listener_task
    if message.guild is None:
        await message.channel.send("perintah ini cuma bisa dipakai di server.")
        return
    voice = message.author.voice
    if not voice or not voice.channel:
        await message.channel.send("masuk ke voice channel dulu ya.")
        return
    try:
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

                # kalau lagi di VC dan Holo nggak lagi ngomong, ingetin lewat suara juga
                if turn_task is None or turn_task.done():
                    for g in client.guilds:
                        vc = g.voice_client
                        if vc and vc.is_connected():
                            turn_task = asyncio.create_task(speak_only(vc, text))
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
                if vc:
                    if turn_task and not turn_task.done():
                        await asyncio.wait([turn_task])      # tunggu Holo selesai ngomong
                    turn_task = asyncio.create_task(speak_only(vc, text))
        except Exception as e:
            print(f"[timer error: {e}]")


def ask_idle():
    r = requests.post(IDLE_URL, timeout=600)
    r.raise_for_status()
    return r.json()["reply"]


async def idle_loop():
    """Ngomong duluan SEKALI kalau owner lama diem, baru boleh lagi setelah owner aktif."""
    global turn_task, idle_done
    await client.wait_until_ready()
    while not client.is_closed():
        await asyncio.sleep(10)
        if idle_done or time.monotonic() - last_activity < IDLE_MINUTES * 60:
            continue
        if turn_task and not turn_task.done():
            continue
        idle_done = True
        started = last_activity
        try:
            reply = await asyncio.to_thread(ask_idle)
            if not reply or last_activity != started:       # owner keburu ngomong: batal
                continue
            user = client.get_user(OWNER_ID) or await client.fetch_user(OWNER_ID)
            await user.send(reply)
            vc = next((g.voice_client for g in client.guilds
                       if g.voice_client and g.voice_client.is_connected()), None)
            if vc and not (turn_task and not turn_task.done()):
                turn_task = asyncio.create_task(speak_only(vc, reply))
        except Exception as e:
            print(f"[idle error: {e}]")


@client.event
async def on_ready():
    global reminder_task, timer_task, idle_task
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


@client.event
async def on_message(message):
    global turn_task
    if message.author.bot or message.author.id not in ALLOWED:
        return

    text = message.content.strip()
    if not text and not message.attachments:
        return

    is_owner = message.author.id == OWNER_ID

    # temen: DM = selalu bales, server = kalau di-mention / disebut namanya / di-reply
    if not is_owner:
        in_dm = message.guild is None
        mentioned = client.user in message.mentions
        named = bool(NAME_RE.search(text))
        replied = False
        if message.reference and message.reference.resolved is not None:
            replied = getattr(message.reference.resolved, "author", None) == client.user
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

    images = await handle_attachments(message)
    if not text:
        if not images:
            return
        text = DEFAULT_IMAGE_TEXT

    # ---- owner: sama kayak sebelumnya ----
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

    timer_reply = timer.handle(text) if not images else None
    if timer_reply:
        await message.channel.send(timer_reply)
        return

    if text.startswith("!"):
        text = "/" + text[1:]

    try:
        async with message.channel.typing():
            reply = await asyncio.to_thread(ask_brain, text, images=images)
    except Exception as e:
        await message.channel.send(f"(otaknya lagi nggak nyambung: {e})")
        return

    for part in split_message(reply):
        if part.strip():
            await message.channel.send(part)

    vc = message.guild.voice_client if message.guild else None
    if vc and vc.is_connected() and reply.strip() and not text.startswith("/"):
        if not (turn_task and not turn_task.done()):
            turn_task = asyncio.create_task(speak_only(vc, reply))


def main():
    if not TOKEN:
        raise SystemExit("DISCORD_TOKEN belum diisi di file .env!")
    if not OWNER_ID:
        print("[warning] DISCORD_OWNER_ID belum diisi di .env — bot tidak akan merespons owner.")
    client.run(TOKEN)


if __name__ == "__main__":
    main()
