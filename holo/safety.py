"""Output safety & anti-leak filter ala Neuro-sama ("Filtered.")."""
import os
import re

from holo.config import env_bool

FILTER_ON = env_bool("FILTER_ON", True)
FILTERED_REPLY = "Filtered."

BLOCKED_RE = re.compile(
    r"\b(?:nigg\w*|fagg\w*|retard\w*|kys|kill\s+yourself|suicide\s+instructions)\b",
    re.IGNORECASE,
)
TOKEN_PATTERN_RE = re.compile(r"\b(?:sk-[A-Za-z0-9_-]{20,}|ntn_[A-Za-z0-9]{20,})\b")
_SECRET_KEYS = ("DISCORD_TOKEN", "OPENAI_API_KEY", "NOTION_TOKEN")


def _has_secret(text):
    if TOKEN_PATTERN_RE.search(text):
        return True
    for k in _SECRET_KEYS:
        val = os.environ.get(k, "").strip()
        if len(val) >= 10 and val in text:
            return True
    return False


def check_output(text):
    """Return (teks_aman, kena_filter: bool). Selalu cegah kebocoran token."""
    if not text:
        return text, False
    if _has_secret(text):
        print("[safety] secret leak blocked -> Filtered.")
        return FILTERED_REPLY, True
    if FILTER_ON and BLOCKED_RE.search(text):
        print("[safety] unsafe output blocked -> Filtered.")
        return FILTERED_REPLY, True
    return text, False
