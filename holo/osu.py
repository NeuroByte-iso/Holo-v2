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
MILESTONES = (100, 200, 300, 500, 750, 1000)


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


def _mods(d):
    m = _g(d, "play.mods.name") or _g(d, "play.mods.str") or ""
    if not isinstance(m, str):
        return ""
    m = m.strip()
    return "" if not m or m.upper() in ("NM", "NONE") else f" +{m}"


def _hp_pct(d):
    hp = _g(d, "play.hp.normal")
    if not isinstance(hp, (int, float)):
        return None
    if hp <= 1.0:
        return max(0.0, min(100.0, hp * 100.0))
    return max(0.0, min(100.0, hp / 2.0))


def _total_hits(d):
    return sum((_g(d, f"play.hits.{k}", 0) or 0) for k in ("300", "100", "50", "0"))


class OsuWatcher:
    def __init__(self, on_event):
        self.on_event = on_event          # fungsi(kind, text), dipanggil dari thread watcher
        self.data = {}
        self.connected = False
        self._prev_state = None
        self._prev_combo = 0
        self._prev_hits = 0
        self._peak_combo = 0
        self._hit_milestones = set()
        self._hp_ready = False
        self._low_hp_warned = False
        self._last = 0.0

    # ---------- koneksi ----------
    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            try:
                ws = websocket.create_connection(TOSU_WS, timeout=15)
                self.connected = True
                while True:
                    self._handle(json.loads(ws.recv()))
            except Exception:
                self.connected = False
                time.sleep(3)             # tosu belum nyala / osu! ditutup: coba lagi

    def _reset_play(self):
        self._peak_combo = 0
        self._hit_milestones.clear()
        self._hp_ready = False
        self._low_hp_warned = False

    # ---------- deteksi event ----------
    def _handle(self, d):
        self.data = d
        st = _g(d, "state.name", "")
        combo = _g(d, "play.combo.current", 0) or 0
        hits = _total_hits(d)
        hp = _hp_pct(d)

        if st != self._prev_state:
            if st == "play":
                self._reset_play()
                self._emit("start", force=True)
            elif st == "resultScreen":
                self._emit("result", force=True)
            elif st == "fail":
                self._emit("fail", force=True)
            self._prev_state = st
        elif st == "play":
            if self._prev_hits > 10 and hits == 0 and self._prev_combo >= 20:
                self._reset_play()
                self._emit("retry")
            else:
                if combo > self._peak_combo:
                    self._peak_combo = combo
                if self._prev_combo >= COMBO_BREAK_MIN and combo == 0:
                    self._emit("combo_break", lost_combo=self._prev_combo)
                else:
                    for m in MILESTONES:
                        if combo >= m and m not in self._hit_milestones:
                            self._hit_milestones.add(m)
                            if m >= 200 or not self._hit_milestones - {m}:
                                self._emit("milestone", milestone=m)
                            break
                if hp is not None:
                    if hp >= 50:
                        self._hp_ready = True
                        self._low_hp_warned = False
                    elif self._hp_ready and not self._low_hp_warned and hp < 20:
                        self._low_hp_warned = True
                        self._emit("low_hp")

        self._prev_combo = combo
        self._prev_hits = hits

    def _emit(self, kind, force=False, **info):
        now = time.monotonic()
        if not force and now - self._last < COOLDOWN:
            return
        self._last = now
        try:
            self.on_event(kind, self.describe(kind, **info))
        except Exception as e:
            print(f"[osu event error: {e}]")

    # ---------- teks buat LLM ----------
    @property
    def playing(self):
        return _g(self.data, "state.name") == "play"

    def status_text(self):
        if not self.connected:
            return "tosu belum tersambung (pastikan tosu & osu! menyala)."
        st = _g(self.data, "state.name", "unknown")
        song = f"{_g(self.data, 'beatmap.artist', '?')} - {_g(self.data, 'beatmap.title', '?')} [{_g(self.data, 'beatmap.version', '?')}]"
        return f"tosu tersambung | state: {st} | map: {song}{_mods(self.data)}"

    def describe(self, kind, **info):
        d = self.data
        song = f"{_g(d, 'beatmap.artist', '?')} - {_g(d, 'beatmap.title', '?')} [{_g(d, 'beatmap.version', '?')}]"
        mods = _mods(d)
        stars = _g(d, "beatmap.stats.stars.live")
        acc = _num(_g(d, "play.accuracy"))
        miss = _g(d, "play.hits.0", 0)
        pp = _num(_g(d, "play.pp.current"), 0)
        combo = _g(d, "play.combo.current", 0) or 0
        max_combo = _g(d, "play.combo.max", self._peak_combo) or self._peak_combo
        rank = _g(d, "play.rank.current", "")

        if kind == "start":
            extra = f" ({stars:.2f} stars{mods})" if isinstance(stars, (int, float)) else mods
            return f"The user just started playing {song}{extra}."
        if kind == "milestone":
            m = info.get("milestone", combo)
            return f"The user just hit a {m} combo on {song} with {acc}% accuracy!"
        if kind == "combo_break":
            lost = info.get("lost_combo", self._prev_combo)
            return f"The user just broke a {lost} combo on {song}. Accuracy {acc} percent, {miss} misses so far."
        if kind == "low_hp":
            return f"The user's HP is critically low while playing {song} (combo {combo}, {miss} misses) — hanging on!"
        if kind == "retry":
            return f"The user quickly restarted {song} after breaking a run."
        if kind == "fail":
            return f"The user just failed on {song}."
        if kind == "result":
            note = ""
            if miss == 0 and max_combo > 0:
                note = " Full Combo!"
            elif miss == 1:
                note = " 1-miss choke!"
            rank_str = f"Rank {rank}, " if rank else ""
            return f"The user just finished {song}{mods}. {rank_str}Accuracy {acc} percent, {miss} misses, max combo {max_combo}, about {pp} pp.{note}"
        return f"{song}{mods}"

    def context(self):
        """Satu baris buat ditaruh di bagian akhir system prompt (kosong kalau lagi nggak main)."""
        st = _g(self.data, "state.name")
        d = self.data
        song = f"{_g(d, 'beatmap.artist', '?')} - {_g(d, 'beatmap.title', '?')} [{_g(d, 'beatmap.version', '?')}]"
        mods = _mods(d)
        acc = _num(_g(d, "play.accuracy"))
        miss = _g(d, "play.hits.0", 0)
        if st == "play":
            stars = _g(d, "beatmap.stats.stars.live")
            star_s = f"{stars:.2f}* " if isinstance(stars, (int, float)) else ""
            combo = _g(d, "play.combo.current", 0) or 0
            hp = _hp_pct(d)
            hp_s = f", HP {hp:.0f}%" if hp is not None else ""
            return f"Playing osu!: {song} ({star_s}{mods.strip()}), {combo}x combo, {acc}% acc, {miss} misses{hp_s}."
        if st == "resultScreen":
            rank = _g(d, "play.rank.current", "?")
            pp = _num(_g(d, "play.pp.current"), 0)
            return f"On osu! result screen: {song}{mods}, rank {rank}, {acc}% acc, {miss} misses, {pp} pp."
        return ""
