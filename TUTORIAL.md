# Panduan Instalasi & Menjalankan Holo (macOS & Windows)

Panduan ini disusun dari nol agar project bisa langsung dijalankan di **macOS** maupun **Windows**.

---

## 1. Prasyarat (Wajib Terinstall)

Sebelum mulai, pastikan sudah terinstall:
1. **Python 3.10 atau 3.11** (disarankan 3.11; pastikan `git` juga terinstall karena salah satu package di-install dari GitHub).
2. **FFmpeg** (wajib untuk memutar suara di Discord Voice Channel).
3. **Opus** (khusus macOS agar Discord voice bisa berjalan).
4. **Ollama** (jika ingin pakai LLM lokal gratis & memori jangka panjang) — download di [ollama.com](https://ollama.com).

### Install Prasyarat di macOS
Buka **Terminal**, lalu jalankan (menggunakan Homebrew):
```bash
brew install python@3.11 git ffmpeg opus
```

### Install Prasyarat di Windows
Buka **PowerShell**, lalu jalankan (menggunakan `winget`):
```powershell
winget install Python.Python.3.11
winget install Git.Git
winget install Gyan.FFmpeg
```
> Setelah install di Windows, **tutup lalu buka ulang PowerShell** supaya perintah `python`, `git`, dan `ffmpeg` dikenali.

---

## 2. Siapkan Model Ollama (Jika Pakai Mode Lokal / Memori Panjang)

Install Ollama dari [ollama.com](https://ollama.com), pastikan aplikasi Ollama berjalan, lalu download modelnya:

```bash
# Model utama LLM (wajib kalau HOLO_PROVIDER=ollama)
ollama pull qwen3:8b

# Model embedding untuk memori jangka panjang (opsional tapi disarankan)
ollama pull nomic-embed-text
```

> **Catatan:** Kalau kamu hanya ingin pakai **OpenAI** (`HOLO_PROVIDER=openai`) tanpa install Ollama, tidak masalah — Holo tetap jalan tanpa memori jangka panjang.

---

## 3. Install Dependency Python

Masuk ke folder project ini lewat Terminal / PowerShell.

### Di macOS
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

### Di Windows (PowerShell)
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install --upgrade pip
pip install -r requirements.txt
```
> Jika PowerShell menolak `Activate.ps1` karena Execution Policy, jalankan dulu sekali:
> `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

---

## 4. Buat Bot Discord & Ambil Token

1. Buka [Discord Developer Portal](https://discord.com/developers/applications) -> **New Application**.
2. Masuk ke menu **Bot** -> klik **Reset Token** -> copy token-nya (`DISCORD_TOKEN`).
3. Masih di menu **Bot**, scroll ke bawah ke bagian **Privileged Gateway Intents**, lalu **AKTIFKAN**:
   - **Message Content Intent** (wajib!)
4. Masuk ke **OAuth2 -> URL Generator**:
   - Centang scope: `bot`
   - Centang permission: `Send Messages`, `Read Message History`, `Connect`, `Speak`
   - Buka link yang dihasilkan untuk mengundang bot ke server Discord kamu.
5. Ambil **User ID Discord kamu** (`DISCORD_OWNER_ID`):
   - Di aplikasi Discord: **Settings -> Advanced -> aktifkan Developer Mode**.
   - Klik kanan profil kamu -> **Copy User ID**.

---

## 5. Konfigurasi File `.env`

Copy file `.env.example` menjadi `.env`:

- **macOS:**
  ```bash
  cp .env.example .env
  ```
- **Windows (PowerShell):**
  ```powershell
  Copy-Item .env.example .env
  ```

Lalu buka file `.env` dan isi minimal bagian berikut:

```env
OWNER_NAME=NamaKamu

# Pilih "ollama" (gratis/lokal) atau "openai" (butuh API key)
HOLO_PROVIDER=ollama
OPENAI_API_KEY=

# Wajib untuk Discord Bot
DISCORD_TOKEN=paste-token-bot-discord-di-sini
DISCORD_OWNER_ID=paste-user-id-discord-kamu-di-sini
# Opsional: ID Discord teman yang boleh ikut ngobrol (pisahkan koma)
DISCORD_FRIEND_IDS=
```

> **Penting:** Jangan pernah membagikan file `.env` yang sudah berisi token/API key ke orang lain! File `.env` sudah otomatis diabaikan Git melalui `.gitignore`.

---

## 6. Menjalankan Holo

Kamu butuh **2 jendela Terminal / PowerShell** (pastikan keduanya sudah mengaktifkan `.venv`).

### Terminal 1 — Jalankan Brain Server (Otak Holo)
- **macOS:**
  ```bash
  source .venv/bin/activate
  python run_server.py
  ```
- **Windows (PowerShell):**
  ```powershell
  .\.venv\Scripts\Activate.ps1
  python run_server.py
  ```
Tunggu sampai muncul pesan `Uvicorn running on http://127.0.0.1:8000`.

### Terminal 2 — Jalankan Discord Bot
- **macOS:**
  ```bash
  source .venv/bin/activate
  python run_bot.py
  ```
- **Windows (PowerShell):**
  ```powershell
  .\.venv\Scripts\Activate.ps1
  python run_bot.py
  ```
Jika berhasil, akan muncul:
```text
Logged in as NamaBot#1234
opus loaded: True
```

### Alternatif: Mode Terminal / CLI (Tanpa Discord)
Jika hanya ingin ngobrol lewat terminal (ketik atau tekan Enter untuk bicara lewat mic), pastikan Terminal 1 (`run_server.py`) menyala, lalu di Terminal 2 jalankan:
```bash
python run_cli.py
```

---

## 7. Fitur Opsional: VOICEVOX & RVC

Secara default, `.env.example` menonaktifkan VOICEVOX dan RVC (`false`) sehingga Holo langsung memakai **Edge-TTS** (gratis, ringan, langsung jalan tanpa setup tambahan).

Jika kamu ingin memakai suara kustom:
1. **VOICEVOX (suara Jepang lebih natural)**:
   - Install & jalankan VOICEVOX Engine (cek di browser `http://127.0.0.1:50021/docs`).
   - Di `.env`, ubah `VOICEVOX_ON=true` dan sesuaikan `VOICEVOX_SPEAKER`.
2. **RVC (ubah suara TTS jadi suara karakter kustom)**:
   - Jalankan RVC WebUI/API di port `7897`.
   - Di `.env`, ubah `RVC_ON=true`, lalu isi `RVC_MODEL`, `RVC_INDEX`, dan `RVC_INDEX_DROPDOWN`.

---

## 8. Troubleshooting Umum

| Masalah | Penyebab & Solusi |
| :--- | :--- |
| `opus loaded: False` di macOS | Jalankan `brew install opus`, lalu restart `run_bot.py`. |
| `ffmpeg was not found` | Install FFmpeg (lihat Langkah 1), lalu tutup & buka ulang terminal. |
| Bot online tapi tidak balas chat | Pastikan **Message Content Intent** aktif di Discord Developer Portal, dan `DISCORD_OWNER_ID` di `.env` sudah benar. |
| `(otaknya lagi nggak nyambung)` | Pastikan `run_server.py` sedang berjalan di Terminal 1 pada port `8000`. |
| `OpenAI error` / `Ollama error` | Cek `HOLO_PROVIDER` di `.env`. Jika `ollama`, pastikan aplikasi Ollama menyala dan model `qwen3:8b` sudah di-pull. Jika `openai`, pastikan `OPENAI_API_KEY` valid. |
| Bot tidak dengar suara di VC | Pastikan `discord.py==2.7.1`, `davey==0.1.4`, dan fork `discord-ext-voice-recv` terinstall sesuai `requirements.txt`. |
