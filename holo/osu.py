"""Baca data osu! lewat tosu (WebSocket) dan ubah jadi event buat komentator Holo.

Butuh: pip install websocket-client
tosu harus jalan (default http://127.0.0.1:24050) dan osu! (stable / lazer) kebuka.
Modul ini cuma MEMBACA data. Nggak ngontrol game sama sekali.
"""
import json
import os
import threading
import time

import websocket

import holo.config  # noqa: F401  (biar .env kebaca)
from holo.config import env_int

TOSU_WS = os.environ.get("TOSU_WS", "ws://127.0.0.1:24050/websocket/v2")
COOLDOWN = env_int("OSU_COOLDOWN", 20)      # detik minimal antar komentar saat main
COMBO_BREAK_MIN = env_int("OSU_COMBO_BREAK_MIN", 50)   # combo minimal yang dihitung "sayang banget"


def _g(d, path, default=None):
    """Ambil nilai bersarang aman: _g(data, 'play.combo.current', 0)."""
    for k in path.split("."):
        if not isinstance(d, dict):
            return default
        d = d.get(k)
        if d is None:
            return default
    return d


def _num(v, nd=1, default="?"):
    return f"{v:.{nd}f}" if isinstance(v, (int, float)) else default


class OsuWatcher:
    def __init__(self, on_event):
        self.on_event = on_event          # fungsi(kind, text), dipanggil dari thread watcher
        self.data = {}
        self._prev_state = None
        self._prev_combo = 0
        self._last = 0.0

    # ---------- koneksi ----------
    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            try:
                ws = websocket.create_connection(TOSU_WS, timeout=15)
                while True:
                    self._handle(json.loads(ws.recv()))
            except Exception:
                time.sleep(3)             # tosu belum nyala / osu! ditutup: coba lagi

    # ---------- deteksi event ----------
    def _handle(self, d):
        self.data = d
        st = _g(d, "state.name", "")
        combo = _g(d, "play.combo.current", 0) or 0

        if st != self._prev_state:
            if st == "play":
                self._emit("start", force=True)
            elif st == "resultScreen":
                self._emit("result", force=True)
            self._prev_state = st
        elif st == "play" and self._prev_combo >= COMBO_BREAK_MIN and combo == 0:
            self._emit("combo_break")
        self._prev_combo = combo

    def _emit(self, kind, force=False):
        now = time.monotonic()
        if not force and now - self._last < COOLDOWN:
            return
        self._last = now
        try:
            self.on_event(kind, self.describe(kind))
        except Exception as e:
            print(f"[osu event error: {e}]")

    # ---------- teks buat LLM ----------
    @property
    def playing(self):
        return _g(self.data, "state.name") == "play"

    def describe(self, kind):
        d = self.data
        song = f"{_g(d, 'beatmap.artist', '?')} - {_g(d, 'beatmap.title', '?')} [{_g(d, 'beatmap.version', '?')}]"
        stars = _g(d, "beatmap.stats.stars.live")
        acc = _num(_g(d, "play.accuracy"))
        miss = _g(d, "play.hits.0", "?")
        pp = _num(_g(d, "play.pp.current"), 0)

        if kind == "start":
            extra = f" ({stars:.2f} stars)" if isinstance(stars, (int, float)) else ""
            return f"The user just started playing {song}{extra}."
        if kind == "combo_break":
            return f"The user just broke a big combo on {song}. Accuracy {acc} percent, {miss} misses so far."
        if kind == "result":
            return f"The user just finished {song}. Accuracy {acc} percent, {miss} misses, about {pp} pp."
        return song

    def context(self):
        """Satu baris buat ditaruh di bagian akhir system prompt (kosong kalau lagi nggak main)."""
        if not self.playing:
            return ""
        return f"The user is currently playing osu!: {self.describe('start')}"