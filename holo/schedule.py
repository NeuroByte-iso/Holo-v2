import json
import os
import time

import requests

from datetime import datetime, date, timedelta

from holo.config import data_path

SCHEDULE_FILE = data_path("schedule.json")


# ---------------- NOTION (opsional) ----------------
# Aktif kalau dua variabel ini diisi di .env.
# Default cocok untuk database Tasks Life OS: Name (title), Date (date), Done (checkbox).
# Isi NOTION_KIND_COL=Kind di .env hanya kalau database punya kolom select Kind.
NOTION_TOKEN = os.environ.get("NOTION_TOKEN", "").strip()
NOTION_SOURCE = os.environ.get("NOTION_DATA_SOURCE_ID", "").strip()
NOTION_TITLE_COL = os.environ.get("NOTION_TITLE_COL", "Name").strip() or "Name"
NOTION_DATE_COL = os.environ.get("NOTION_DATE_COL", "Date").strip() or "Date"
NOTION_DONE_COL = os.environ.get("NOTION_DONE_COL", "Done").strip() or "Done"
NOTION_KIND_COL = os.environ.get("NOTION_KIND_COL", "").strip()
USE_NOTION = bool(NOTION_TOKEN and NOTION_SOURCE)
CACHE_SEC = 60
_cache = {"at": None, "events": []}
_EXAM_WORDS = ("exam", "ujian", "uts", "uas", "kuis", "quiz")


def _notion(method, path, body):
    r = requests.request(method, f"https://api.notion.com/v1/{path}", json=body, timeout=10,
                         headers={"Authorization": f"Bearer {NOTION_TOKEN}",
                                  "Notion-Version": "2025-09-03"})
    r.raise_for_status()
    return r.json()


def _infer_kind(title):
    low = title.lower()
    return "exam" if any(w in low for w in _EXAM_WORDS) else "task"


def _to_event(page):
    p = page.get("properties") or {}
    date_obj = (p.get(NOTION_DATE_COL) or {}).get("date") or {}
    start = date_obj.get("start") or ""
    if len(start) < 10:
        return None
    title_parts = (p.get(NOTION_TITLE_COL) or {}).get("title") or []
    title = "".join(t.get("plain_text", "") for t in title_parts).strip() or "(tanpa judul)"
    kind_col = NOTION_KIND_COL or ("Kind" if "Kind" in p else "")
    kind = (((p.get(kind_col) or {}).get("select") or {}).get("name") if kind_col else None) or _infer_kind(title)
    return {"id": page["id"], "date": start[:10], "title": title, "kind": kind, "done": False}


def _notion_load():
    if _cache["at"] is not None and time.monotonic() - _cache["at"] < CACHE_SEC:
        return _cache["events"]
    body = {"page_size": 100,
            "filter": {"and": [{"property": NOTION_DONE_COL, "checkbox": {"equals": False}},
                               {"property": NOTION_DATE_COL, "date": {"is_not_empty": True}}]},
            "sorts": [{"property": NOTION_DATE_COL, "direction": "ascending"}]}
    try:
        events = []
        while True:
            data = _notion("POST", f"data_sources/{NOTION_SOURCE}/query", body)
            for page in data.get("results", []):
                ev = _to_event(page)
                if ev:
                    events.append(ev)
            if not data.get("has_more"):
                break
            body["start_cursor"] = data["next_cursor"]
        _cache["events"] = events
    except Exception as e:                      # Notion mati: chat tetap jalan, pakai data terakhir
        print(f"[notion error: {e}]")
    _cache["at"] = time.monotonic()
    return _cache["events"]


def load_events():
    if USE_NOTION:
        return _notion_load()
    if os.path.exists(SCHEDULE_FILE):
        with open(SCHEDULE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return []

def save_events(events):
    with open(SCHEDULE_FILE, "w", encoding="utf-8") as f:
        json.dump(events, f, ensure_ascii=False, indent=2)

def add_event(date_str, title, kind="task"):
    d = datetime.strptime(date_str, "%Y-%m-%d").date() 
    if USE_NOTION:
        props = {
            NOTION_TITLE_COL: {"title": [{"text": {"content": title}}]},
            NOTION_DATE_COL: {"date": {"start": d.isoformat()}},
            NOTION_DONE_COL: {"checkbox": False},
        }
        if NOTION_KIND_COL:
            props[NOTION_KIND_COL] = {"select": {"name": kind}}
        _notion("POST", "pages", {
            "parent": {"type": "data_source_id", "data_source_id": NOTION_SOURCE},
            "properties": props,
        })
        _cache["at"] = None
        return
    events = load_events()
    events.append({"date": d.isoformat(), "title": title, "kind": kind, "done": False})
    events.sort(key=lambda e: e["date"])
    save_events(events)

def mark_done(i):
    if i < 0:
        raise IndexError("event index cannot be negative")
    events = load_events()
    if USE_NOTION:
        _notion("PATCH", f"pages/{events[i]['id']}", {"properties": {NOTION_DONE_COL: {"checkbox": True}}})
        _cache["at"] = None
        return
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