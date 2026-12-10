"""Memori jangka panjang: simpan tiap giliran obrolan ke SQLite, cari yang maknanya mirip pakai embedding Ollama."""
import os
import sqlite3
import threading
from datetime import datetime

import numpy as np

from holo.config import data_path

DB_FILE = data_path("longmem.db")
EMBED_MODEL = os.environ.get("EMBED_MODEL", "nomic-embed-text")
MIN_SCORE = 0.6      # kemiripan minimal (0-1). Naikin kalau Holo sering ngungkit hal nggak nyambung, turunin kalau dia jarang inget
MIN_CHARS = 8        # pesan user yang lebih pendek dari ini nggak disimpan ("hi", "ok")

_lock = threading.Lock()
_cache = None        # (matrix ternormalisasi, daftar baris) -- di-load ulang tiap ada data baru
_warned = False


def _db():
    con = sqlite3.connect(DB_FILE)
    con.execute("CREATE TABLE IF NOT EXISTS turns ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, user_text TEXT, reply_text TEXT, emb BLOB)")
    try:
        con.execute("ALTER TABLE turns ADD COLUMN user_id TEXT DEFAULT 'owner'")
    except sqlite3.OperationalError:
        pass
    return con


def _embed(text, kind):
    import ollama
    r = ollama.embed(model=EMBED_MODEL, input=f"{kind}: {text}")   # nomic-embed-text butuh prefix ini
    v = np.array(r["embeddings"][0], dtype=np.float32)
    return v / (np.linalg.norm(v) + 1e-9)


def _warn(e):
    global _warned
    if not _warned:
        _warned = True
        print(f"\n[longmem mati, Holo jalan tanpa memori panjang: {e}]")


def save(user_text, reply_text, user_id="owner"):
    global _cache
    user_text, reply_text = user_text.strip(), reply_text.strip()
    if len(user_text) < MIN_CHARS or not reply_text or user_text.startswith("/"):
        return
    try:
        emb = _embed(f"{user_text}\n{reply_text}", "search_document")
        with _lock:
            con = _db()
            with con:
                con.execute("INSERT INTO turns (ts, user_text, reply_text, emb, user_id) VALUES (?, ?, ?, ?, ?)",
                            (datetime.now().isoformat(timespec="minutes"), user_text, reply_text,
                             emb.tobytes(), user_id))
            con.close()
            _cache = None
    except Exception as e:
        _warn(e)


def save_async(user_text, reply_text, user_id="owner"):
    threading.Thread(target=save, args=(user_text, reply_text, user_id), daemon=True).start()


def _load():
    global _cache
    if _cache is None:
        con = _db()
        rows = con.execute("SELECT ts, user_text, reply_text, emb, COALESCE(user_id, 'owner') FROM turns").fetchall()
        con.close()
        if rows:
            mat = np.stack([np.frombuffer(r[3], dtype=np.float32) for r in rows])
            _cache = (mat, [(r[0], r[1], r[2], r[4]) for r in rows])
        else:
            _cache = (np.zeros((0, 1), dtype=np.float32), [])
    return _cache


def search(query, k=3, exclude_users=(), user_id="owner"):
    if len(query.strip()) < MIN_CHARS or query.startswith("/"):
        return []
    try:
        q = _embed(query, "search_query")
        with _lock:
            mat, rows = _load()
        if not rows:
            return []
        scores = mat @ q
        mine = np.array([r[3] == user_id for r in rows])
        scores = np.where(mine, scores, -1.0)          # memori orang lain nggak pernah kebaca
        out = []
        for i in np.argsort(-scores)[: k + len(exclude_users) + 5]:
            if scores[i] < MIN_SCORE:
                break
            ts, u, r, _ = rows[i]
            if u in exclude_users:
                continue
            out.append((ts[:10], u, r[:300]))
            if len(out) == k:
                break
        return out
    except Exception as e:
        _warn(e)
        return []