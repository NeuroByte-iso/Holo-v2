import json, os, threading, time
import websocket

TOSU_WS = os.environ.get("TOSU_WS", "ws://127.0.0.1:24050/websocket/v2")
COOLDOWN = 20   # detik minimal antar komentar saat main


def _g(d, path, default=None):
    for k in path.split("."):
        if not isinstance(d, dict):
            return default
        d = d.get(k)
        if d is None:
            return default
    return d


class OsuWatcher:
    def __init__(self, on_event):
        self.on_event = on_event          # fungsi(kind, text)
        self.data = {}
        self._prev_state = None
        self._prev_combo = 0
        self._last = 0.0

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            try:
                ws = websocket.create_connection(TOSU_WS, timeout=15)
                while True:
                    self._handle(json.loads(ws.recv()))
            except Exception:
                time.sleep(3)              # tosu belum nyala / osu! ditutup: coba lagi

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
        elif st == "play" and self._prev_combo >= 50 and combo == 0:
            self._emit("combo_break")
        self._prev_combo = combo

    def _emit(self, kind, force=False):
        now = time.monotonic()
        if not force and now - self._last < COOLDOWN:
            return
        self._last = now
        self.on_event(kind, self.describe(kind))

    def describe(self, kind):
        d = self.data
        song = f"{_g(d,'beatmap.artist','?')} - {_g(d,'beatmap.title','?')} [{_g(d,'beatmap.version','?')}]"
        stars = _g(d, "beatmap.stats.stars.live")
        acc = _g(d, "play.accuracy")
        miss = _g(d, "play.hits.0")
        pp = _g(d, "play.pp.current")
        if kind == "start":
            return f"The user just started playing {song}" + (f" ({stars:.2f} stars)." if stars else ".")
        if kind == "combo_break":
            return f"The user just broke a combo on {song}. Accuracy {acc}%, {miss} misses."
        if kind == "result":
            return f"The user finished {song}. Accuracy {acc}%, {miss} misses, about {pp} pp."
        return song

    def context(self):
        """Satu baris buat ditaruh di bagian akhir system prompt."""
        if _g(self.data, "state.name") != "play":
            return ""
        return f"The user is currently playing osu!: {self.describe('start')}"