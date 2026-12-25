import os
import queue
import threading
import time
import asyncio

from fastapi import Body, FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from pydantic import BaseModel

from holo import brain, tools
from holo.config import data_path
from holo.emotion import EMOTIONS

app = FastAPI()
turn_lock = threading.Lock()

AVATAR_DIR = data_path("avatar")
_state_lock = threading.Lock()
_live_state = {
    "status": "idle",       # idle | thinking | speaking
    "text": "",
    "speaker": "",
    "emotion": "neutral",   # salah satu dari holo.emotion.EMOTIONS
    "updated": time.time(),
}


def _set_state(status=None, text=None, speaker=None, emotion=None):
    with _state_lock:
        if status is not None:
            _live_state["status"] = status
        if text is not None:
            _live_state["text"] = text
        if speaker is not None:
            _live_state["speaker"] = speaker
        if emotion in EMOTIONS:
            _live_state["emotion"] = emotion
        _live_state["updated"] = time.time()


class ChatIn(BaseModel):
    text: str
    source: str = "unknown"
    speak: bool = False
    user_id: str = "owner"
    user_name: str = ""
    images: list[str] = []      # base64; cuma dipakai kalau user_id == "owner"
    show_overlay: bool = False  # True hanya untuk chat stream/VC/live agar privasi DM/jadwal nggak bocor
    game_context: str = ""      # status live game (mis. osu! dari tosu)
    screen_context: str = ""    # ringkasan layar & window 1 detik terakhir dari ScreenEye


class IdleIn(BaseModel):
    kind: str = "idle"
    images: list[str] = []
    text: str = ""              # dipakai kind="osu": deskripsi event dari game


class StateIn(BaseModel):
    status: str | None = None
    text: str | None = None
    speaker: str | None = None
    emotion: str | None = None


class IngestIn(BaseModel):
    path: str
    name: str = ""


def run_turn(text, speak, on_piece=None, user_id="owner", user_name="", images=None,
             cancel_event=None, show_overlay=False, game_context="", screen_context=""):
    with turn_lock:
        if show_overlay:
            _set_state(status="thinking", speaker=user_name or user_id, emotion="neutral")
        try:
            reply = brain.generate_reply(
                text, on_piece=on_piece, speak_out=speak,
                user_id=user_id, user_name=user_name, images=images,
                cancel_event=cancel_event,
                game_context=game_context,
                screen_context=screen_context,
                on_emotion=(lambda e: _set_state(emotion=e)) if show_overlay else None,
            )
            if reply and show_overlay and brain.get_mode(user_id) != "study":
                _set_state(text=reply)
            return reply
        finally:
            if not speak and show_overlay:
                _set_state(status="idle")


@app.get("/health")
def health():
    with _state_lock:
        st = _live_state["status"]
    return {"ok": True, "provider": brain.PROVIDER, "status": st}


@app.get("/state")
def get_state():
    with _state_lock:
        return dict(_live_state)


@app.post("/state")
def update_state(body: StateIn):
    _set_state(status=body.status, text=body.text, speaker=body.speaker, emotion=body.emotion)
    with _state_lock:
        return dict(_live_state)


@app.get("/avatar/{name}.png")
def get_avatar(name: str):
    if name not in ("idle", "thinking", "speaking", *EMOTIONS):
        raise HTTPException(status_code=404, detail="avatar state not found")
    path = os.path.join(AVATAR_DIR, f"{name}.png")
    if not os.path.exists(path):
        raise HTTPException(status_code=404, detail="avatar image not found")
    return FileResponse(path, media_type="image/png")


_OVERLAY_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Holo Overlay</title>
<style>
  html, body { margin: 0; padding: 0; background: transparent; font-family: "Segoe UI", sans-serif; color: #fff; }
  .wrap { position: fixed; bottom: 24px; left: 24px; right: 24px; display: flex; align-items: flex-end; gap: 16px; }
  .avatar { width: 140px; height: 140px; border-radius: 20px; background: rgba(20, 22, 32, 0.78);
            border: 2px solid rgba(255,255,255,0.18); display: flex; align-items: center; justify-content: center;
            overflow: hidden; flex-shrink: 0; transition: transform .15s ease, border-color .2s ease; }
  .avatar.speaking { transform: translateY(-6px) scale(1.03); border-color: #7ee787; }
  .avatar.thinking { border-color: #f2cc60; }
  .avatar.speaking.emo-happy { border-color: #ffd866; }
  .avatar.speaking.emo-excited { border-color: #ff9f43; }
  .avatar.speaking.emo-shy { border-color: #ff8fb1; }
  .avatar.speaking.emo-teasing { border-color: #c792ea; }
  .avatar.speaking.emo-sad { border-color: #6c9bd2; }
  .avatar.speaking.emo-surprised { border-color: #5ee6ff; }
  .avatar.speaking.emo-caring { border-color: #8ee4af; }
  .avatar.speaking.emo-tired { border-color: #9aa0a6; }
  .avatar img { width: 100%; height: 100%; object-fit: cover; display: none; }
  .badge { font-size: 13px; letter-spacing: .08em; text-transform: uppercase; opacity: .85; padding: 8px 12px; text-align: center; }
  .box { background: rgba(15, 17, 26, 0.82); border: 1px solid rgba(255,255,255,0.15); border-radius: 16px;
         padding: 14px 18px; max-width: 780px; box-shadow: 0 8px 28px rgba(0,0,0,.35); }
  .name { font-size: 13px; font-weight: 700; color: #a5d6ff; margin-bottom: 4px; }
  .text { font-size: 20px; line-height: 1.4; white-space: pre-wrap; }
</style>
</head>
<body>
<div class="wrap">
  <div id="avatar" class="avatar idle emo-neutral">
    <img id="img" alt="">
    <div id="fallback" class="badge">HOLO: IDLE</div>
  </div>
  <div id="box" class="box" style="display:none;">
    <div class="name">Holo</div>
    <div id="text" class="text"></div>
  </div>
</div>
<script>
// Gambar opsional di data/avatar/: idle.png, thinking.png, speaking.png,
// dan per emosi: neutral/happy/excited/shy/teasing/sad/surprised/caring/tired.png
const ok = {};
let current = "";
function probe(name) {
  if (name in ok) return;
  ok[name] = false;
  const im = new Image();
  im.onload = () => { ok[name] = true; };
  im.src = "/avatar/" + name + ".png";
}
function candidates(st, emo) {
  if (st === "speaking") return [emo, "speaking", "idle"];
  if (st === "thinking") return ["thinking", "idle"];
  return ["idle"];
}
async function poll() {
  try {
    const r = await fetch("/state");
    const s = await r.json();
    const st = ["idle", "thinking", "speaking"].includes(s.status) ? s.status : "idle";
    const emo = s.emotion || "neutral";
    document.getElementById("avatar").className = "avatar " + st + " emo-" + emo;
    const list = candidates(st, emo);
    list.forEach(probe);
    const pick = list.find(n => ok[n]);
    const img = document.getElementById("img");
    const fb = document.getElementById("fallback");
    if (pick) {
      if (pick !== current) { img.src = "/avatar/" + pick + ".png"; current = pick; }
      img.style.display = "block";
      fb.style.display = "none";
    } else {
      img.style.display = "none";
      fb.style.display = "block";
      fb.textContent = "HOLO: " + st.toUpperCase() + (st === "speaking" ? " (" + emo.toUpperCase() + ")" : "");
    }
    const box = document.getElementById("box");
    const txt = document.getElementById("text");
    if (s.text) {
      box.style.display = "block";
      txt.textContent = s.text;
    }
  } catch (e) {}
}
setInterval(poll, 350);
poll();
</script>
</body>
</html>"""


@app.get("/overlay")
def overlay():
    """OBS Browser Source overlay (transparan, opsional PNGTuber di data/avatar/{idle,thinking,speaking}.png)."""
    return HTMLResponse(_OVERLAY_HTML)


@app.post("/chat")
def chat(body: ChatIn):
    text = body.text.strip()
    if not text:
        return {"reply": ""}
    if body.user_id == "owner":                     # command jadwal & tools cuma buat lo
        cmd = brain.handle_command(text)
        if cmd is None and not body.images:
            with turn_lock:
                cmd = brain.handle_schedule(text)
        if cmd is not None:
            return {"reply": cmd}
    images = body.images if body.user_id == "owner" else None
    game_ctx = body.game_context.strip()[:400] if body.user_id == "owner" else ""
    screen_ctx = body.screen_context.strip()[:800] if body.user_id == "owner" else ""
    return {"reply": run_turn(text, body.speak, user_id=body.user_id,
                              user_name=body.user_name, images=images,
                              show_overlay=body.show_overlay, game_context=game_ctx,
                              screen_context=screen_ctx)}


@app.post("/chat_stream")
def chat_stream(body: ChatIn):
    text = body.text.strip()
    if not text:
        def empty():
            yield ""
        return StreamingResponse(empty(), media_type="text/plain; charset=utf-8")

    if body.user_id == "owner":
        cmd = brain.handle_command(text)
        if cmd is None and not body.images:
            with turn_lock:
                cmd = brain.handle_schedule(text)
        if cmd is not None:
            def one():
                yield cmd
            return StreamingResponse(one(), media_type="text/plain; charset=utf-8")

    images = body.images if body.user_id == "owner" else None
    game_ctx = body.game_context.strip()[:400] if body.user_id == "owner" else ""
    screen_ctx = body.screen_context.strip()[:800] if body.user_id == "owner" else ""
    q = queue.Queue()
    DONE = object()
    cancel_event = threading.Event()

    def worker():
        try:
            run_turn(text, body.speak, on_piece=q.put,
                     user_id=body.user_id, user_name=body.user_name, images=images,
                     cancel_event=cancel_event, show_overlay=body.show_overlay,
                     game_context=game_ctx, screen_context=screen_ctx)
        except Exception as e:
            if not cancel_event.is_set():
                q.put(f"\n[error: {e}]")
        finally:
            q.put(DONE)

    threading.Thread(target=worker, daemon=True).start()

    async def gen():
        try:
            while True:
                item = await asyncio.to_thread(q.get)
                if item is DONE:
                    break
                yield item
        finally:
            cancel_event.set()

    return StreamingResponse(gen(), media_type="text/plain; charset=utf-8")


@app.post("/idle")
def idle(body: IdleIn = Body(default_factory=IdleIn)):
    """Holo ngomong duluan ('idle', 'yap', 'watch', atau 'osu'). Kalau lagi sibuk jawab, lewati aja."""
    kind = body.kind if body.kind in ("idle", "yap", "watch", "osu") else "idle"
    event_text = body.text.strip()[:500]
    if kind == "osu" and not event_text:
        return {"reply": ""}
    if not turn_lock.acquire(blocking=False):
        return {"reply": ""}
    try:
        images = body.images
        if kind == "watch" and not images:
            images = [tools.grab_screen()]
        show_overlay = kind in ("yap", "watch", "osu")
        if show_overlay:
            _set_state(status="thinking", speaker="owner", emotion="neutral")
        desc_box = [""]
        kwargs = dict(
            kind=kind, images=images, text=event_text,
            on_emotion=(lambda e: _set_state(emotion=e)) if show_overlay else None,
        )
        if kind == "watch":
            kwargs["on_desc"] = lambda d: desc_box.__setitem__(0, d)
        reply = brain.generate_idle(**kwargs)
        if reply and show_overlay:
            _set_state(text=reply)
        out = {"reply": reply}
        if desc_box[0]:
            out["screen_desc"] = desc_box[0]
        return out
    finally:
        if kind in ("yap", "watch", "osu"):
            _set_state(status="idle")
        turn_lock.release()


@app.post("/ingest")
def ingest(body: IngestIn):
    """Baca file yang sudah disimpan di data/uploads. Nggak pegang turn_lock biar chat tetap jalan."""
    path = os.path.realpath(body.path)
    if not path.startswith(os.path.realpath(tools.UPLOAD_DIR) + os.sep):
        return {"reply": "path nggak valid."}
    name = body.name or os.path.basename(path)
    try:
        _, n = tools.ingest_file(path, name)
        return {"reply": f"udah kubaca: {name} ({n} potongan). tanya aja soal isinya."}
    except Exception as e:
        return {"reply": f"gagal baca file {name}: {e}"}