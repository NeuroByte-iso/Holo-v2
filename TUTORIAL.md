# Panduan Instalasi & Menjalankan Holo (`Holo-share`)

Panduan ini disusun agar project di folder ini bisa langsung dijalankan di **Windows** maupun **macOS** menggunakan struktur baru (`run_server.py`, `run_bot.py`, `run_cli.py`, folder `holo/`, dan `data/`).

---

## Ringkasan Cepat (Kalau Sudah Pernah Setup di Folder Lama)

Kalau di laptop kamu sebelumnya sudah terinstall **Python 3.10/3.11**, **Git**, **FFmpeg**, **Ollama** (dan model `qwen3:8b` / `nomic-embed-text`), serta **Bot Discord** sudah dibuat, kamu **tidak perlu ulang dari Langkah 1**. Cukup lakukan ini di folder `Holo-share`:

1. Buat & aktifkan `.venv`, lalu install dependency (lihat **Langkah 3** — kalau belum ada `.venv` di folder ini).
2. Copy `.env.example` menjadi `.env`, lalu isi minimal `OWNER_NAME`, `DISCORD_TOKEN`, `DISCORD_OWNER_ID`, dan setting LLM/VOICEVOX/RVC (lihat **Langkah 5**).
3. *(Opsional)* Kalau mau bawa jadwal atau memori dari folder lama, copy `schedule.json` / `longmem.db` / `memory.json` ke folder `data/`. Kalau mau mulai bersih, biarkan `data/` kosong.
4. Langsung lompat ke **Langkah 6 — Menjalankan Holo**.

---

## 1. Prasyarat (Wajib Terinstall)

Sebelum mulai dari nol, pastikan sudah terinstall:
1. **Python 3.10 atau 3.11** (disarankan 3.11) + **Git** (wajib karena salah satu library Discord voice di-install dari GitHub).
2. **FFmpeg** (wajib untuk memutar suara di Discord Voice Channel).
3. **Opus** (khusus macOS agar Discord voice bisa berjalan; di Windows sudah ikut dengan `discord.py`).
4. **Ollama** (jika ingin pakai LLM lokal gratis & memori jangka panjang) — download di [ollama.com](https://ollama.com).

### Install Prasyarat di Windows (PowerShell)
```powershell
winget install Python.Python.3.11
winget install Git.Git
winget install Gyan.FFmpeg
```
> Setelah install di Windows, **tutup lalu buka ulang PowerShell** supaya perintah `python`, `git`, dan `ffmpeg` dikenali.

### Install Prasyarat di macOS (Terminal + Homebrew)
```bash
brew install python@3.11 git ffmpeg opus
```

---

## 2. Siapkan Model Ollama (Untuk LLM Lokal & Memori Panjang)

Install Ollama dari [ollama.com](https://ollama.com), pastikan aplikasi Ollama berjalan, lalu download modelnya:

```bash
# Model utama LLM (wajib kalau HOLO_PROVIDER=ollama)
ollama pull qwen3:8b

# Model embedding untuk memori jangka panjang (disarankan)
ollama pull nomic-embed-text
```

Untuk baca foto/layar (`!watch`, foto soal):

```bash
ollama pull qwen2.5vl:7b
```

> **Catatan:** Jika hanya ingin memakai **OpenAI** (`HOLO_PROVIDER=openai`) tanpa install Ollama, Holo tetap bisa berjalan (hanya fitur memori jangka panjang `longmem` yang otomatis nonaktif).

---

## 3. Buat Virtual Environment & Install Dependency

Buka Terminal / PowerShell di dalam folder root project ini (`Holo-share`).

### Di Windows (PowerShell)
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install --upgrade pip
pip install -r requirements.txt
```
> Jika PowerShell menolak `Activate.ps1` karena Execution Policy, jalankan sekali saja:
> `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

### Di macOS
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

---

## 4. Siapkan Bot Discord, Token, & User ID

1. Buka [Discord Developer Portal](https://discord.com/developers/applications).
   - **Kalau belum punya bot:** klik **New Application** → isi nama (misal `Holo`) → **Create**.
   - **Kalau sudah punya bot sebelumnya:** langsung klik aplikasi bot kamu di daftar.
2. Masuk ke menu **Bot** (di sidebar kiri):
   - Klik **Reset Token** → konfirmasi → **Copy** token yang muncul (ini untuk `DISCORD_TOKEN`).
   - Scroll ke bagian **Privileged Gateway Intents**, lalu **AKTIFKAN `Message Content Intent`** → **Save Changes**. *(Wajib aktif agar bot bisa membaca pesan teks).*
3. **Jika bot belum ada di server Discord kamu**, undang lewat **OAuth2 → URL Generator**:
   - Centang **Scopes**: `bot`.
   - Centang **Bot Permissions**: `Send Messages`, `Read Message History`, `Connect`, `Speak`.
   - Buka **Generated URL** di paling bawah untuk mengundang bot ke server kamu.
4. Ambil **User ID Discord kamu** (`DISCORD_OWNER_ID`):
   - Di aplikasi Discord: **Settings → Advanced → aktifkan Developer Mode**.
   - Klik kanan profil kamu → **Copy User ID**.

---

## 5. Buat & Isi File `.env`

Jangan edit kode Python untuk mengisi token/ID — semua pengaturan sekarang dibaca dari file `.env` lewat `holo/config.py`.

Copy file `.env.example` menjadi `.env`:

- **Windows (PowerShell):**
  ```powershell
  Copy-Item .env.example .env
  ```
- **macOS:**
  ```bash
  cp .env.example .env
  ```

Buka `.env`, lalu sesuaikan bagian berikut *(tulis tanpa tanda kutip dan tanpa spasi di sekitar `=`)*:

### Pengaturan Dasar (Wajib)
```env
BOT_NAME=Holo
OWNER_NAME=NamaKamu

# Pilih "ollama" (lokal/gratis) atau "openai" (butuh API key)
HOLO_PROVIDER=ollama
OLLAMA_MODEL=qwen3:8b
OPENAI_MODEL=gpt-4o-mini
OPENAI_API_KEY=

# Discord
DISCORD_TOKEN=paste-token-bot-discord-di-sini
DISCORD_OWNER_ID=paste-user-id-discord-kamu-di-sini

# Opsional: User ID Discord teman yang boleh ngobrol (pisahkan dengan koma)
DISCORD_FRIEND_IDS=
```

### Pengaturan Suara Tambahan (Opsional)
Secara default, `.env.example` menonaktifkan VOICEVOX dan RVC (`false`) agar Holo langsung memakai **Edge-TTS** tanpa setup tambahan. Kalau kamu mau pakai VOICEVOX dan/atau RVC:

```env
# VOICEVOX (untuk suara Jepang)
VOICEVOX_ON=true
VOICEVOX_URL=http://127.0.0.1:50021
VOICEVOX_SPEAKER=14

# RVC (mengubah suara TTS menjadi model suara Holo)
RVC_ON=true
RVC_URL=http://localhost:7897/run
RVC_MODEL=holo.pth
RVC_INDEX=C:\path\lengkap\ke\file.index
RVC_INDEX_DROPDOWN=logs\holo\nama_file.index
```

> **Penting:** Jangan pernah membagikan atau meng-upload file `.env` yang berisi token/API key. File `.env` dan isi folder `data/` sudah otomatis diabaikan Git lewat `.gitignore`.

---

## 6. Menjalankan Holo

### A. Nyalakan Service Pendukung (Sesuai `.env` Kamu)
1. **Ollama**: pastikan berjalan jika `HOLO_PROVIDER=ollama` atau ingin memakai `longmem` (`nomic-embed-text`).
2. **VOICEVOX Engine** *(jika `VOICEVOX_ON=true`)*: jalankan aplikasinya, lalu pastikan bisa dibuka di `http://127.0.0.1:50021/docs`.
3. **RVC WebUI** *(jika `RVC_ON=true`)*: jalankan `go-web.bat` di folder instalasi RVC WebUI kamu sampai aktif di port `7897`.

### B. Jalankan Brain Server & Discord Bot
Kamu butuh **2 jendela Terminal / PowerShell** di folder `Holo-share` (pastikan `.venv` aktif di keduanya):

**Terminal 1 — Jalankan Brain Server (Otak Holo):**
- **Windows (PowerShell):**
  ```powershell
  .\.venv\Scripts\Activate.ps1
  python run_server.py
  ```
- **macOS:**
  ```bash
  source .venv/bin/activate
  python run_server.py
  ```
Tunggu sampai muncul pesan `Uvicorn running on http://127.0.0.1:8000`.

**Terminal 2 — Jalankan Discord Bot:**
- **Windows (PowerShell):**
  ```powershell
  .\.venv\Scripts\Activate.ps1
  python run_bot.py
  ```
- **macOS:**
  ```bash
  source .venv/bin/activate
  python run_bot.py
  ```
Jika berhasil, akan muncul:
```text
Logged in as NamaBot#1234
opus loaded: True
```

### Alternatif: Mode Terminal / CLI (Tanpa Discord)
Jika hanya ingin ngobrol lewat terminal (ketik pesan, atau tekan **Enter** kosong untuk bicara lewat mikrofon), pastikan Terminal 1 (`run_server.py`) menyala, lalu di Terminal 2 jalankan:
```bash
python run_cli.py
```

---

**Cara cepat di Windows:** klik dua kali `start.bat` untuk menyalakan server dan bot sekaligus.

---

## 7. Cara Pakai di Discord & Data Runtime

### Perintah untuk Owner (`DISCORD_OWNER_ID`)
- **Voice Channel:**
  - `!join` — Holo masuk ke voice channel tempat kamu berada dan mulai mendengarkan suara kamu.
  - `!beep` — Tes output audio di voice channel.
  - `!leave` — Holo keluar dari voice channel.
- **Jadwal:**
  - `!add YYYY-MM-DD jenis judul` — Tambah jadwal (contoh: `!add 2026-12-20 exam UTS Kalkulus`).
  - `!list` — Lihat daftar jadwal aktif.
  - `!done N` — Tandai jadwal nomor `N` selesai.
  - `!help` — Lihat daftar command jadwal.
- **Chat biasa:** Kirim pesan teks biasa di channel atau DM, Holo akan membalas (dan ikut berbicara di VC jika sedang terhubung).

### Fitur Lain (khusus owner)
| Fitur | Cara pakai |
| :--- | :--- |
| Konfirmasi jadwal | Ketik "besok ada ujian kalkulus", lalu jawab `ya` atau `nggak` |
| Mode belajar / santai | `!study` / `!chat`, cek dengan `!mode` |
| Materi kuliah | Upload PDF/DOCX/PPTX/TXT/kode, tunggu dibaca, lalu tanya. `!docs`, `!deldoc N` |
| Foto soal | Kirim foto + "kerjain step by step" |
| Link web | Tempel link + "rangkumin ini dong" |
| Nonton layar | `!watch`, `!watch live [detik]` (mata 1 detik + reaksi otomatis), `!watch eye` (pasif), `!watch on 2`, `!watch status`, `!watch off` |
| Mode cerewet spontan | `!yap on [detik]` / `!yap off` (nyeletuk otomatis saat hening di VC/stream) |
| Mini-game | `!play sambung`, `!play tebak`, `!play trivia`, `!play score`, `!play stop` |
| Gaya kepribadian | `!vibe cozy` (hangat) / `!vibe neuro` (sassy ala Neuro-sama) |
| Timer & alarm | `!timer 25 menit belajar`, `!alarm jam 07.00`, `!timers`, `!cancel N` |
| Komentator osu! | `!osu on`, `!osu off`, `!osu status`, `!osu` (komentar sekali) |
| Bantuan | `!help` |

### Untuk Streaming
- **Overlay OBS:** tambahkan Browser Source ke `http://127.0.0.1:8000/overlay`. Avatar opsional di `data/avatar/`: `idle.png`, `thinking.png`, `speaking.png`, atau per emosi (`happy.png`, `shy.png`, `teasing.png`, dll.).
- **Chat Twitch (hanya baca):** isi `TWITCH_CHANNEL` di `.env`.
- **osu!:** jalankan tosu dan osu!, isi `OSU_ON=true`, restart bot.
- **Filter keamanan:** aktif default (`FILTER_ON=true`), mengganti kata terlarang / kebocoran secret menjadi `"Filtered."`.
- **Idle:** Holo ngomong duluan setelah `IDLE_MINUTES` menit sepi (`0` = mati), atau pakai `!yap on` untuk mode stream.

### Jadwal di Notion (Opsional)
1. Database butuh kolom `Name` (Title), `Date` (Date), `Done` (Checkbox). `Kind` (Select) opsional.
2. Buat internal integration di notion.so/my-integrations (izin read, insert, update), lalu copy token.
3. Di database: **••• → Connections** → pilih integration tersebut.
4. **Settings → Manage data sources** → copy data source ID.
5. Isi `.env`, lalu restart server dan bot:
```env
NOTION_TOKEN=token-kamu
NOTION_DATA_SOURCE_ID=data-source-id-kamu
# hanya kalau nama kolom beda:
# NOTION_TITLE_COL=Name
# NOTION_DATE_COL=Date
# NOTION_DONE_COL=Done
# hanya kalau ada kolom select Kind:
# NOTION_KIND_COL=Kind
```
Kalau dikosongkan, jadwal disimpan di `data/schedule.json`. Perubahan dari Notion terbaca maksimal sekitar 1 menit.

### Interaksi Teman (`DISCORD_FRIEND_IDS`)
- Teman yang ID-nya masuk di `DISCORD_FRIEND_IDS` bisa ikut ngobrol lewat teks dan Voice Channel (saat Holo sudah `!join`), serta ikut main `!play` mini-game di server.
- Untuk teks: bot membalas teman jika lewat **DM**, **mention** bot, **reply** pesan bot, menyebut kata **`holo`** di server, atau saat mini-game aktif di channel tersebut.
- Memori tiap teman dipisahkan otomatis di `data/memories/<user_id>.json` dan terisolasi di `data/longmem.db`. Jadwal pribadi dan `memory.json` owner tidak pernah dibagikan ke teman.

### Lokasi Data Runtime (`data/`)
Saat Holo dipakai, semua data pribadi tersimpan otomatis di dalam folder `data/`:
- `data/memory.json` — Memori jangka pendek & ringkasan percakapan owner.
- `data/memories/<id>.json` — Memori jangka pendek per teman.
- `data/longmem.db` — Database memori jangka panjang (SQLite + embedding).
- `data/schedule.json` — Daftar jadwal owner.

*(Notebook training RVC tersedia di `notebooks/rvc_train_clean.ipynb` jika ingin melatih ulang model suara `.pth` / `.index`).*

---

## 8. Troubleshooting Umum

| Masalah | Penyebab & Solusi |
| :--- | :--- |
| `DISCORD_TOKEN belum diisi di file .env!` | Belum membuat file `.env` di folder root `Holo-share`, atau nilai `DISCORD_TOKEN=` masih kosong. |
| `opus loaded: False` di macOS | Jalankan `brew install opus`, lalu restart `python run_bot.py`. |
| `ffmpeg was not found` | Install FFmpeg (Langkah 1), lalu tutup & buka ulang terminal agar `PATH` terbaca. |
| Bot online tapi tidak balas chat | Pastikan **Message Content Intent** aktif di Discord Developer Portal, dan `DISCORD_OWNER_ID` di `.env` sudah benar. |
| `(otaknya lagi nggak nyambung)` | Pastikan `python run_server.py` sedang berjalan di Terminal 1 pada port `8000` (dan `BRAIN_URL` di `.env` sesuai). |
| `OpenAI error` / `Ollama error` | Cek `HOLO_PROVIDER` di `.env`. Jika `ollama`, pastikan Ollama menyala dan `qwen3:8b` sudah di-pull. Jika `openai`, pastikan `OPENAI_API_KEY` valid. |
| `[longmem mati...]` di terminal | Ollama belum nyala atau model `nomic-embed-text` belum di-pull (`ollama pull nomic-embed-text`). |
| `[RVC error, pakai suara TTS biasa]` | RVC WebUI belum jalan di port `7897`, atau `RVC_MODEL` / `RVC_INDEX` / `RVC_INDEX_DROPDOWN` di `.env` tidak cocok dengan file di folder RVC WebUI. |
| Bot motong omongannya sendiri di VC | Kamu pakai speaker sehingga suara bot masuk mic. Set `BARGE_IN = False` di `holo/discord_bot.py` atau gunakan headphone. |
| Bot tidak dengar suara di VC | Pastikan `discord.py==2.7.1`, `davey==0.1.4`, dan fork `discord-ext-voice-recv` terinstall sesuai `requirements.txt`. |
| `[notion error: ...]` | 401 = token salah. 404 = integration belum disambungkan atau data source ID salah. 400 = nama/tipe kolom tidak cocok. |

---

## 9. Menjalankan Test
```bash
pip install httpx
python -m unittest discover -s tests -v
```