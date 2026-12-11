import json
import os

from datetime import datetime, date, timedelta

from holo.config import data_path

SCHEDULE_FILE = data_path("schedule.json")


def load_events():
    if os.path.exists(SCHEDULE_FILE):
        with open(SCHEDULE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return []

def save_events(events):
    with open(SCHEDULE_FILE, "w", encoding="utf-8") as f:
        json.dump(events, f, ensure_ascii=False, indent=2)

def add_event(date_str, title, kind="task"):
    d = datetime.strptime(date_str, "%Y-%m-%d").date() 
    events = load_events()
    events.append({"date": d.isoformat(), "title": title, "kind": kind, "done": False})
    events.sort(key=lambda e: e["date"])
    save_events(events)

def mark_done(i):
    if i < 0:
        raise IndexError("event index cannot be negative")
    events = load_events()
    events[i]["done"] = True
    save_events(events)

def _when(left):
    if left < 0:
        return f"{-left} days overdue"
    if left == 0:
        return "today"
    if left == 1:
        return "tomorrow"
    return f"in {left} days"

def upcoming(days = 90):
    today = date.today()
    out = []
    for e in load_events():
        if e["done"]:
            continue
        left = (date.fromisoformat(e["date"]) - today).days
        if 0 <= left <= days:
            out.append((left,e))
    return out

def format_for_prompt(days = 90, max_items = 12):
    items = upcoming(days)[:max_items]
    return "\n".join([f"- {e['title']} ({e['kind']}) on {e['date']} ({_when(left)})" for left,e in items])

def due_soon(days = 3):
    return upcoming(days)

def list_text():
    today = date.today()
    rows = []
    for i, e in enumerate(load_events()):
        if e["done"]:
            continue
        left = (date.fromisoformat(e["date"]) - today).days
        rows.append(f"[{i}] {e['date']} ({_when(left)}): {e['kind']} : {e['title']}")
    return "\n".join(rows) or "(no upcoming events)" 

# ---------------- REMINDER PROAKTIF ----------------
REMIND_FILE = data_path("reminders_sent.json")
REMIND_AT = (3, 1, 0)   # diingetin saat H-3, H-1, dan hari H


def _load_sent():
    if os.path.exists(REMIND_FILE):
        try:
            with open(REMIND_FILE, "r", encoding="utf-8") as f:
                return set(json.load(f))
        except (json.JSONDecodeError, OSError):
            return set()
    return set()


def reminders_to_send():
    """Daftar (sisa_hari, event, key) yang sudah waktunya diingetin dan belum pernah dikirim di tahap itu."""
    sent = _load_sent()
    out = []
    for left, e in upcoming(max(REMIND_AT)):
        stage = min(t for t in REMIND_AT if t >= left)
        key = f"{e['date']}|{e['title']}|{stage}"
        if key not in sent:
            out.append((left, e, key))
    return out


def mark_reminded(keys):
    sent = _load_sent() | set(keys)
    cutoff = (date.today() - timedelta(days=7)).isoformat()
    sent = {k for k in sent if k.split("|")[0] >= cutoff}   # buang catatan lama
    with open(REMIND_FILE, "w", encoding="utf-8") as f:
        json.dump(sorted(sent), f, ensure_ascii=False, indent=2)


def reminder_text(items):
    bits = []
    for left, e, _ in items:
        when = "hari ini" if left == 0 else "besok" if left == 1 else f"{left} hari lagi"
        bits.append(f"{e['title']} ({e['kind']}) {when}")
    return "Eh, ingat ya: " + "; ".join(bits) + "."