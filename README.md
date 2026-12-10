# Holo AI Companion

**Holo** adalah AI companion / asisten suara personal (terinspirasi dari Neuro-sama) yang bisa diajak ngobrol lewat teks maupun suara secara *real-time* di **Discord (Text & Voice Channel)** atau **Terminal (CLI)**.

## Fitur Utama
- **Multi-bahasa otomatis**: Mendeteksi dan membalas sesuai bahasa user (Indonesia, Inggris, Jepang).
- **LLM Fleksibel**: Mendukung **Ollama** (lokal, gratis) dan **OpenAI** (dengan fallback otomatis ke Ollama).
- **Memori Jangka Panjang**: Menyimpan dan mengingat percakapan lama memakai SQLite + embedding (`nomic-embed-text`).
- **Manajemen Jadwal**: Catat tugas/ujian lewat `/add`, `/list`, `/done`, `/help`.
- **Discord Voice Real-time**: Mendengarkan suara via Faster-Whisper (dengan VAD & fitur *barge-in* untuk memotong omongan bot) dan membalas dengan suara via Edge-TTS, VOICEVOX (opsional), serta RVC (opsional).

## Struktur Folder

```text
Holo-main/
├── .env.example          # Template konfigurasi (copy -> .env)
├── requirements.txt      # Daftar library Python
├── README.md             # Ringkasan project
├── TUTORIAL.md           # Panduan instalasi & menjalankan (macOS & Windows)
├── run_server.py         # Jalankan Brain Server (FastAPI)
├── run_bot.py            # Jalankan Discord Bot
├── run_cli.py            # Jalankan mode Terminal (CLI)
├── holo/                 # Kode inti aplikasi
│   ├── config.py         # Loader .env & konfigurasi
│   ├── brain.py          # Otak LLM, persona, memori, jadwal
│   ├── brain_server.py   # FastAPI server (/chat, /chat_stream)
│   ├── discord_bot.py    # Discord bot (text & voice)
│   ├── cli_client.py     # Client terminal
│   ├── ears.py           # Speech-to-Text (Faster-Whisper)
│   ├── voice.py          # Text-to-Speech (Edge-TTS / VOICEVOX)
│   ├── rvc.py            # Client RVC Voice Conversion
│   ├── longmem.py        # Memori jangka panjang (SQLite + embedding)
│   └── schedule.py       # Pencatat jadwal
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
- `!join` — Holo masuk ke voice channel tempat kamu berada
- `!leave` — Holo keluar dari voice channel
- `!beep` — Tes output audio di voice channel
- `!add YYYY-MM-DD jenis judul` — Tambah jadwal (contoh: `!add 2026-12-20 exam UTS Kalkulus`)
- `!list` — Lihat daftar jadwal
- `!done N` — Tandai jadwal nomor `N` selesai
- `!help` — Lihat daftar command jadwal
