# Holo AI Companion

**Holo** adalah AI companion / asisten suara personal (terinspirasi dari Neuro-sama) yang bisa diajak ngobrol lewat teks maupun suara secara *real-time* di **Discord (Text & Voice Channel)** atau **Terminal (CLI)**.

## Fitur Utama
- **Multi-bahasa otomatis**: Mendeteksi dan membalas sesuai bahasa user (Indonesia, Inggris, Jepang).
- **LLM Fleksibel**: Mendukung **Ollama** (lokal, gratis) dan **OpenAI** (dengan fallback otomatis ke Ollama).
- **Memori Jangka Panjang**: Menyimpan dan mengingat percakapan lama memakai SQLite + embedding (`nomic-embed-text`).
- **Manajemen Jadwal**: Catat tugas/ujian lewat `/add`, `/list`, `/done`, atau chat biasa (Holo minta konfirmasi dulu). Bisa disimpan lokal atau di **Notion**, plus reminder H-3, H-1, dan hari H.
- **Mode Belajar & Tools**: Baca file materi (PDF/DOCX/PPTX), foto soal, link web, dan web search.
- **Timer & Alarm**: `!timer 25 menit belajar`, `!alarm jam 07.00`.
- **Streaming**: Overlay OBS (`/overlay`), chat Twitch (baca saja), nonton layar (`!watch`), dan komentator osu! via tosu.
- **Discord Voice Real-time**: Mendengarkan suara via Faster-Whisper (dengan VAD & fitur *barge-in* untuk memotong omongan bot) dan membalas dengan suara via Edge-TTS, VOICEVOX (opsional), serta RVC (opsional).

## Struktur Folder

```text
Holo-share/
├── .env.example          # Template konfigurasi (copy -> .env)
├── requirements.txt      # Daftar library Python
├── README.md             # Ringkasan project
├── TUTORIAL.md           # Panduan instalasi & menjalankan (macOS & Windows)
├── start.bat             # Launcher sekali klik (Windows)
├── run_server.py         # Jalankan Brain Server (FastAPI)
├── run_bot.py            # Jalankan Discord Bot
├── run_cli.py            # Jalankan mode Terminal (CLI)
├── tune_rvc.py           # Uji beberapa nilai transpose RVC
├── holo/                 # Kode inti aplikasi
│   ├── config.py         # Loader .env & konfigurasi
│   ├── brain.py          # Otak LLM, persona, vibe, memori, jadwal
│   ├── brain_server.py   # FastAPI server (/chat, /chat_stream, /idle, /overlay)
│   ├── discord_bot.py    # Discord bot (text, multi-speaker voice, watch, game)
│   ├── emotion.py        # Parser tag emosi ([happy], [shy], dll.)
│   ├── live_chat.py      # Pembaca chat Twitch (opsional)
│   ├── minigame.py       # Mini-game interaktif (sambung kata, tebak, trivia)
│   ├── osu.py            # Pembaca data osu! via tosu (WebSocket)
│   ├── safety.py         # Filter output & anti-kebocoran secret ("Filtered.")
│   ├── screen_eye.py     # Pemantau window & perubahan layar tiap 1 detik
│   ├── cli_client.py     # Client terminal
│   ├── ears.py           # Speech-to-Text (Faster-Whisper)
│   ├── voice.py          # Text-to-Speech (Edge-TTS / VOICEVOX)
│   ├── rvc.py            # Client RVC Voice Conversion
│   ├── longmem.py        # Memori jangka panjang (SQLite + embedding)
│   ├── schedule.py       # Pencatat jadwal & reminder (lokal / Notion)
│   ├── timer.py          # Timer & alarm
│   └── tools.py          # Web, search, RAG file, vision & screenshot
├── data/                 # Data runtime (otomatis dibuat, tidak di-commit ke Git)
└── notebooks/            # Notebook training model suara RVC (opsional)
```

## Quick Start

Panduan instalasi lengkap dari nol untuk **macOS** dan **Windows** ada di **[TUTORIAL.md](TUTORIAL.md)**.

Ringkasnya:
1. Copy `.env.example` menjadi `.env`, lalu isi `DISCORD_TOKEN`, `DISCORD_OWNER_ID`, dan `OPENAI_API_KEY` (jika pakai OpenAI).
2. Buat virtual environment & install dependency:
   ```bash
   pip install -r requirements.txt
   ```
3. Jalankan **Brain Server** (Terminal 1):
   ```bash
   python run_server.py
   ```
4. Jalankan **Discord Bot** (Terminal 2):
   ```bash
   python run_bot.py
   ```
   Atau jalankan **Mode Terminal / CLI**:
   ```bash
   python run_cli.py
   ```

## Command Discord (Owner)
- `!join` — Holo masuk ke voice channel tempat kamu berada (mendukung owner + teman di `DISCORD_FRIEND_IDS`)
- `!leave` — Holo keluar dari voice channel
- `!beep` — Tes output audio di voice channel
- `!watch` / `!watch live [detik]` / `!watch eye` / `!watch on [menit]` / `!watch status` / `!watch off` — Lihat layar sekali, pantau 1 detik + reaksi otomatis saat berubah, atau berkala
- `!yap on [detik]` / `!yap off` — Mode cerewet spontan ala streamer saat hening di VC/stream
- `!play sambung` / `!play tebak` / `!play trivia` / `!play score` / `!play stop` — Main mini-game bareng Holo (teman di server bisa ikut)
- `!osu` / `!osu on` / `!osu off` / `!osu status` — Komentator osu! via `tosu`
- `!vibe cozy` / `!vibe neuro` — Ganti persona antara Holo hangat atau Neuro-like sassy/chaotic
- `!timer 25 menit belajar` / `!alarm jam 07.00` / `!timers` / `!cancel N` — Timer & alarm
- `!study` / `!chat` / `!mode` — Pindah mode belajar step-by-step atau ngobrol santai
- `!docs` / `!deldoc N` — Lihat atau hapus file materi di RAG (`data/docs.db`)
- `!add YYYY-MM-DD jenis judul` — Tambah jadwal (contoh: `!add 2026-12-20 exam UTS Kalkulus`)
- `!list` — Lihat daftar jadwal
- `!done N` — Tandai jadwal nomor `N` selesai
- `!help` — Lihat daftar command

## Fitur Tambahan (Stream / OBS / Twitch)
- **OBS Overlay**: Buka `http://127.0.0.1:8000/overlay` di OBS Browser Source untuk menampilkan status + subtitle Holo (taruh `idle.png`, `thinking.png`, `speaking.png` di `data/avatar/` jika ingin pakai PNGTuber).
- **Twitch Live Chat**: Isi `TWITCH_CHANNEL=nama_channel` di `.env` agar Holo membaca dan membalas chat penonton saat senggang.


## Bagian Tools
- Upload Slide-DataStructures-W7.pptx → "udah kubaca: ... (42 potongan)" → lalu !study dan tanya "jelasin perbedaan AVL sama red-black tree menurut slide itu".
- Tempel link artikel + "rangkumin ini dong".
- Foto soal Calculus + "kerjain soal ini step by step", lanjut tanya "kenapa langkah 2 begitu?" (deskripsi gambar diingat 5 giliran).

Quick Reminder:
- Web: cuma ~5000 karakter pertama per halaman yang dibaca, dan situs yang isinya dirender JavaScript (SPA) bisa hasilnya kosong. Alamat jaringan lokal (localhost, 192.168.x.x) sengaja diblokir.
- PDF scan: nggak ada teks yang bisa diekstrak, jadi kirim halamannya sebagai foto saja.
- Vision di laptop: panggilan pertama lambat karena model dimuat, dan qwen3 mungkin perlu dimuat ulang setelahnya (keep_alive=0 sengaja dipakai supaya VRAM langsung kosong).
- Tuning RAG: kalau Holo sering ngutip bagian yang nggak nyambung, naikin DOC_MIN_SCORE di .env (misal 0.6). Kalau jarang nemu isi file, turunin (0.5).
- Provider OpenAI: embedding dan vision tetap lewat Ollama, jadi Ollama harus nyala.
- Semua file upload disimpan di data/uploads/ (sudah ke-ignore Git lewat data/*).
- CLI (run_cli.py) belum bisa upload file atau gambar, baru lewat Discord.