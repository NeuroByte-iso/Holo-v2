"""Emotion tag: LLM nulis [happy], [shy], dst. di awal balasan.

Tag itu isyarat diam-diam: dibuang dari teks (jadi nggak kebaca TTS, nggak muncul di
Discord / overlay / memori panjang) dan dikirim sebagai sinyal ekspresi buat avatar.
"""
import re

EMOTIONS = ("neutral", "happy", "excited", "shy", "teasing", "sad", "surprised", "caring", "tired")

# tebakan model yang nggak persis nama resmi -> dipetakan ke yang terdekat
ALIASES = {
    "calm": "neutral", "normal": "neutral", "relaxed": "neutral",
    "laugh": "happy", "laughing": "happy", "smile": "happy", "smiling": "happy", "joy": "happy", "glad": "happy",
    "excite": "excited", "hyped": "excited", "energetic": "excited",
    "blush": "shy", "blushing": "shy", "embarrassed": "shy", "nervous": "shy",
    "playful": "teasing", "smug": "teasing", "tease": "teasing", "mischievous": "teasing",
    "upset": "sad", "down": "sad", "sorry": "sad",
    "surprise": "surprised", "shocked": "surprised", "confused": "surprised",
    "supportive": "caring", "comforting": "caring", "gentle": "caring", "worried": "caring",
    "sleepy": "tired", "yawn": "tired", "exhausted": "tired",
}

TAG_RE = re.compile(r"^\[\s*([A-Za-z_ -]{2,20})\s*\]$")
_TAG_CHARS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ _-")
_DANGLING_RE = re.compile(r"\[[A-Za-z_ -]*")


def normalize(name):
    """'Happy ' -> 'happy', 'blush' -> 'shy', 'interrupted' -> None."""
    n = name.strip().lower().replace("-", "_").replace(" ", "_")
    if n in EMOTIONS:
        return n
    return ALIASES.get(n)


class TagStripper:
    """Buang tag emosi dari teks streaming (potongannya bisa kepecah di tengah tag)."""

    MAX_TAG = 24

    def __init__(self):
        self._hold = ""          # teks yang diawali '[' dan belum ketemu ']'
        self._emitted = False
        self._last = ""
        self._eat_space = False  # habis tag, buang spasi sisa biar nggak dobel

    def _put(self, out, s):
        if self._eat_space:
            if not self._emitted or self._last in (" ", "\n", ""):
                s = s.lstrip(" ")
            self._eat_space = False
        if not self._emitted:
            s = s.lstrip()
        if s:
            out.append(s)
            self._emitted = True
            self._last = s[-1]

    def feed(self, piece):
        """Return (teks_bersih, [emosi baru])."""
        out, emos = [], []
        for ch in piece:
            if self._hold:
                if ch == "]":
                    tag = self._hold + "]"
                    self._hold = ""
                    m = TAG_RE.match(tag)
                    if m:
                        e = normalize(m.group(1))
                        if e:
                            emos.append(e)
                        self._eat_space = True      # tag apa pun (dikenal / nggak) dibuang
                    else:
                        self._put(out, tag)
                elif ch == "[":
                    self._put(out, self._hold)
                    self._hold = "["
                elif ch in _TAG_CHARS and len(self._hold) < self.MAX_TAG:
                    self._hold += ch
                else:
                    lit = self._hold + ch           # bukan tag (misal "[1]"): keluarin apa adanya
                    self._hold = ""
                    self._put(out, lit)
            elif ch == "[":
                self._hold = "["
            else:
                self._put(out, ch)
        return "".join(out), emos

    def flush(self):
        """Akhir stream. Tag yang kepotong ('[hap') dibuang, sisanya dikeluarkan apa adanya."""
        h, self._hold = self._hold, ""
        if not h or _DANGLING_RE.fullmatch(h):
            return ""
        out = []
        self._put(out, h)
        return "".join(out)


def strip_tags(text):
    """Versi sekali jalan buat teks utuh. Return (teks_bersih, [emosi])."""
    s = TagStripper()
    clean, emos = s.feed(text)
    return clean + s.flush(), emos