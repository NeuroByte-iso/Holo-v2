"""Pemantau layar 1 detik (ringan di CPU) + rolling timeline buat Holo.

- Lapisan 1 (tiap 1 detik, ~0 VRAM): cek judul jendela aktif + diff thumbnail layar.
- Lapisan 2 (saat layar berubah drastis / cooldown): panggil on_event(title, img_b64) ke Vision.
"""
import ctypes
import os
import sys
import threading
import time
from collections import deque
from datetime import datetime

import numpy as np

from holo.config import env_int

EYE_INTERVAL_SEC = float(os.environ.get("EYE_INTERVAL_SEC", "1.0"))
EYE_DIFF_THRESHOLD = float(os.environ.get("EYE_DIFF_THRESHOLD", "12.0"))
EYE_VISION_COOLDOWN = env_int("EYE_VISION_COOLDOWN", 12)
EYE_KEEP_TIMELINE = 8
SENSITIVE_WORDS = (
    "password", "bitwarden", "1password", "keepass", "lastpass",
    "incognito", "inprivate", ".env", "developer portal", "bank",
)


def active_window_title():
    """Judul jendela yang sedang aktif di Windows (kosong di OS lain atau kalau gagal)."""
    if sys.platform != "win32":
        return ""
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return ""
        n = user32.GetWindowTextLengthW(hwnd)
        if n <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        return buf.value.strip()
    except Exception:
        return ""


def is_sensitive_title(title):
    low = (title or "").lower()
    return any(w in low for w in SENSITIVE_WORDS)


def _grab_thumb(size=(160, 90)):
    from PIL import ImageGrab
    im = ImageGrab.grab().convert("L").resize(size)
    return np.asarray(im, dtype=np.int16)


def frame_diff(prev_arr, cur_arr):
    if prev_arr is None or cur_arr is None or prev_arr.shape != cur_arr.shape:
        return 0.0
    return float(np.abs(cur_arr - prev_arr).mean())


class ScreenEye:
    def __init__(self, on_event=None, grab_thumb_fn=None, grab_full_fn=None, window_fn=None):
        self.on_event = on_event
        self._grab_thumb = grab_thumb_fn or _grab_thumb
        if grab_full_fn is None:
            from holo.tools import grab_screen
            grab_full_fn = grab_screen
        self._grab_full = grab_full_fn
        self._window_fn = window_fn or active_window_title

        self.enabled = False
        self.vision_auto = False
        self.cooldown_sec = max(3, EYE_VISION_COOLDOWN)
        self.diff_threshold = EYE_DIFF_THRESHOLD
        self.last_private = False

        self._lock = threading.Lock()
        self._timeline = deque(maxlen=EYE_KEEP_TIMELINE)
        self._last_title = ""
        self._prev_thumb = None
        self._last_vision_at = 0.0
        self._started = False
        self._stop = False

    def start(self):
        if self._started:
            return
        self._started = True
        self._stop = False
        threading.Thread(target=self._run, daemon=True).start()

    def stop(self):
        self.enabled = False
        self.vision_auto = False

    def configure(self, enabled=True, vision_auto=False, cooldown_sec=None):
        if cooldown_sec is not None:
            self.cooldown_sec = max(3, int(cooldown_sec))
        self.enabled = enabled
        self.vision_auto = vision_auto
        if enabled:
            self.start()

    def record_vision(self, title, desc):
        clean = " ".join((desc or "").split())[:240]
        if not clean:
            return
        ts = datetime.now().strftime("%H:%M:%S")
        tag = f" ({title})" if title else ""
        with self._lock:
            self._timeline.append(f"[{ts}] Screen{tag}: {clean}")

    def context(self, max_items=5):
        if not self.enabled:
            return ""
        with self._lock:
            items = list(self._timeline)[-max_items:]
            title = self._last_title
            priv = self.last_private
        if priv:
            return "Active window is private (hidden)."
        lines = []
        if title:
            lines.append(f"Current active window: {title}")
        lines.extend(items)
        return "\n".join(lines)

    def status_text(self):
        mode = "live (auto vision)" if (self.enabled and self.vision_auto) else "passive (1s window/diff)" if self.enabled else "off"
        with self._lock:
            title = self._last_title or "(belum terbaca)"
            n = len(self._timeline)
        return f"screen eye: {mode} | cooldown: {self.cooldown_sec}s | window: {title} | timeline: {n}"

    def step(self, now=None):
        """Satu siklus pantauan (1 detik). Dipisah biar gampang dites."""
        if not self.enabled:
            return False
        now = time.monotonic() if now is None else now
        title = self._window_fn() or ""

        if is_sensitive_title(title):
            with self._lock:
                self.last_private = True
                self._prev_thumb = None
            return False

        window_changed = bool(title and title != self._last_title)
        if window_changed:
            ts = datetime.now().strftime("%H:%M:%S")
            with self._lock:
                self._last_title = title
                self.last_private = False
                self._timeline.append(f"[{ts}] Window: {title}")
        else:
            with self._lock:
                self.last_private = False

        try:
            thumb = self._grab_thumb()
        except Exception:
            return False

        diff = frame_diff(self._prev_thumb, thumb)
        self._prev_thumb = thumb

        big_change = diff >= self.diff_threshold or (window_changed and diff >= self.diff_threshold * 0.5)
        if not big_change:
            return False

        if self.vision_auto and self.on_event and (now - self._last_vision_at >= self.cooldown_sec):
            self._last_vision_at = now
            try:
                img = self._grab_full()
                self.on_event(title, img)
                return True
            except Exception as e:
                print(f"[screen_eye vision error: {e}]")
        return False

    def _run(self):
        while not self._stop:
            if self.enabled:
                try:
                    self.step()
                except Exception as e:
                    print(f"[screen_eye error: {e}]")
            time.sleep(max(0.3, EYE_INTERVAL_SEC))
