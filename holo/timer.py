"""Timer & alarm. Disimpan di data/timers.json biar nggak hilang kalau bot di-restart."""
import json
import os
import re
from datetime import datetime, timedelta

from holo.config import data_path

TIMER_FILE = data_path("timers.json")

# cuma kepicu kalau kalimatnya DIAWALI perintah, biar "cara bikin timer di python" nggak ikut
TRIGGER = re.compile(
    r"^\W*(?:(?:holo|tolong|please|bisa|can you)[\s,.]+)*"
    r"(?:(?:set|pasang|setel|bikin|nyalain)\s+(?:(?:a|an)\s+)?)?"
    r"(?:timer|alarm|ingetin|ingatkan|bangunin|remind me|wake me)\b", re.IGNORECASE)
DURATION = re.compile(r"(\d+)\s*(detik|seconds?|secs?|menit|minutes?|mins?|jam|hours?|hrs?|[smh])\b", re.IGNORECASE)
CLOCK = re.compile(r"\b(?:jam|pukul|at)\s*(\d{1,2})(?:[:.](\d{2}))?(?!\d)(?:\s*(pagi|siang|sore|malam|am|pm))?",
                   re.IGNORECASE)
OTHER_DAY = re.compile(r"\b(besok|lusa|tomorrow|tanggal|senin|selasa|rabu|kamis|jumat|sabtu|minggu)\b|\d{4}-\d\d-\d\d",
                       re.IGNORECASE)

USAGE = "contoh: !timer 25 menit belajar, atau !alarm jam 07.00. lihat: !timers, batal: !cancel N"


def _load():
    if os.path.exists(TIMER_FILE):
        with open(TIMER_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return []


def _save(items):
    with open(TIMER_FILE, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)


def parse_time(text, now=None):
    """Return datetime kapan bunyi, atau None."""
    now = now or datetime.now()
    total = 0
    for num, unit in DURATION.findall(CLOCK.sub(" ", text)):
        u = unit.lower()
        mult = 1 if u.startswith(("d", "s")) else 60 if u.startswith("m") else 3600
        total += int(num) * mult
    if 0 < total <= 7 * 86400:
        return now + timedelta(seconds=total)

    m = CLOCK.search(text)
    if not m:
        return None
    hour, minute, part = int(m[1]), int(m[2] or 0), (m[3] or "").lower()
    if part in ("sore", "malam", "pm") and hour < 12:
        hour += 12
    elif part in ("pagi", "am") and hour == 12:
        hour = 0
    if hour > 23 or minute > 59:
        return None
    due = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return due if due > now else due + timedelta(days=1)


def handle(text):
    """Return balasan kalau pesan ini urusan timer, selain itu None."""
    t = text.strip()
    low = t.lower()
    if low in ("!timers", "/timers"):
        items = _load()
        return "\n".join(f"[{i}] {x['due'][5:16].replace('T', ' ')} {x['label']}"
                         for i, x in enumerate(items)) or "(nggak ada timer)"
    if low.startswith(("!cancel", "/cancel")):
        items = _load()
        parts = t.split()
        if len(parts) != 2 or not parts[1].isdigit() or int(parts[1]) >= len(items):
            return "nomor timer nggak ketemu. cek pakai !timers"
        x = items.pop(int(parts[1]))
        _save(items)
        return f"dibatalin: {x['label']}"

    command = low.startswith(("!timer", "!alarm", "/timer", "/alarm"))
    if not command and (not TRIGGER.search(t) or OTHER_DAY.search(t)):
        return None
    due = parse_time(t)
    if due is None:
        return USAGE if command else None
    items = _load()
    items.append({"due": due.isoformat(timespec="seconds"), "label": re.sub(r"^[!/]", "", t)})
    items.sort(key=lambda x: x["due"])
    _save(items)
    day = "" if due.date() == datetime.now().date() else " besok" if (due.date() - datetime.now().date()).days == 1 else f" tanggal {due:%d-%m}"
    return f"oke, aku ingetin jam {due:%H:%M}{day}."


def pop_due():
    """Ambil timer yang udah waktunya (sekalian dihapus dari daftar)."""
    now = datetime.now().isoformat(timespec="seconds")
    items = _load()
    due = [x for x in items if x["due"] <= now]
    if due:
        _save([x for x in items if x["due"] > now])
    return due