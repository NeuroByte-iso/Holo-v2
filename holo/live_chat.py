"""Pembaca live chat Twitch (read-only via IRC anonim, tanpa butuh token).

Aktif otomatis jika TWITCH_CHANNEL diisi di .env.
"""
import asyncio
import random
import re
from collections import deque

PRIVMSG_RE = re.compile(r"^:([^!]+)![^ ]+ PRIVMSG #[^ ]+ :(.*)$")
URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
BLOCKED_RE = re.compile(
    r"\b(?:nigg\w*|fagg\w*|retard\w*|kys|kill\s+yourself)\b",
    re.IGNORECASE,
)


def is_safe_message(text):
    """Filter pesan spam, link, command, atau kata-kata berbahaya sebelum masuk LLM/TTS."""
    t = text.strip()
    if len(t) < 4 or len(t) > 220:
        return False
    if t.startswith(("!", "/", "?")):
        return False
    if URL_RE.search(t) or BLOCKED_RE.search(t):
        return False
    return True


def parse_privmsg(raw_line):
    """Ambil (username, text) dari satu baris IRC Twitch, atau None."""
    m = PRIVMSG_RE.match(raw_line.strip())
    if not m:
        return None
    return m.group(1), m.group(2).strip()


class TwitchChatReader:
    def __init__(self, channel, maxlen=30):
        self.channel = channel.strip().lstrip("#").lower()
        self.queue = deque(maxlen=maxlen)
        self._recent = deque(maxlen=15)
        self._task = None
        self._stop = False

    def start(self):
        if not self.channel or (self._task and not self._task.done()):
            return
        self._stop = False
        self._task = asyncio.create_task(self._run())

    async def stop(self):
        self._stop = True
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    def push_message(self, user, text):
        if not is_safe_message(text):
            return
        low = text.lower()
        if low in self._recent:
            return
        self._recent.append(low)
        self.queue.append((user, text))

    def pop_best(self, bot_name="holo"):
        """Ambil 1 pesan paling menarik dari antrean (prioritas mention / pertanyaan), lalu kosongkan sisa lama."""
        if not self.queue:
            return None
        items = list(self.queue)
        self.queue.clear()

        name_re = re.compile(rf"\b{re.escape(bot_name)}\b", re.IGNORECASE)

        def score(item):
            _, text = item
            s = 0
            if name_re.search(text):
                s += 3
            if "?" in text:
                s += 2
            if len(text) >= 15:
                s += 1
            return s

        return max(items, key=score)

    async def _run(self):
        backoff = 3
        while not self._stop:
            writer = None
            try:
                reader, writer = await asyncio.open_connection("irc.chat.twitch.tv", 6667)
                nick = f"justinfan{random.randint(10000, 99999)}"
                writer.write(f"PASS SCHMOOPIIE\r\nNICK {nick}\r\nJOIN #{self.channel}\r\n".encode("utf-8"))
                await writer.drain()
                print(f"[twitch] connected to #{self.channel}")
                backoff = 3

                while not self._stop:
                    raw = await reader.readline()
                    if not raw:
                        break
                    line = raw.decode("utf-8", errors="replace").strip()
                    if line.startswith("PING"):
                        writer.write(b"PONG :tmi.twitch.tv\r\n")
                        await writer.drain()
                        continue
                    parsed = parse_privmsg(line)
                    if parsed:
                        self.push_message(*parsed)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                print(f"[twitch error: {e}]")
            finally:
                if writer is not None:
                    writer.close()
            if not self._stop:
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 30)
