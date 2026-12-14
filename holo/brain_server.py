import os
import queue
import threading

from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from holo import brain, tools

app = FastAPI()
turn_lock = threading.Lock()


class ChatIn(BaseModel):
    text: str
    source: str = "unknown"
    speak: bool = False
    user_id: str = "owner"
    user_name: str = ""
    images: list[str] = []      # base64; cuma dipakai kalau user_id == "owner"


class IngestIn(BaseModel):
    path: str
    name: str = ""


def run_turn(text, speak, on_piece=None, user_id="owner", user_name="", images=None):
    with turn_lock:
        return brain.generate_reply(text, on_piece=on_piece, speak_out=speak,
                                    user_id=user_id, user_name=user_name, images=images)


@app.post("/chat")
def chat(body: ChatIn):
    text = body.text.strip()
    if not text:
        return {"reply": ""}
    if body.user_id == "owner":                     # command jadwal & tools cuma buat lo
        cmd = brain.handle_command(text)
        if cmd is not None:
            return {"reply": cmd}
    images = body.images if body.user_id == "owner" else None
    return {"reply": run_turn(text, body.speak, user_id=body.user_id,
                              user_name=body.user_name, images=images)}


@app.post("/chat_stream")
def chat_stream(body: ChatIn):
    text = body.text.strip()
    if not text:
        def empty():
            yield ""
        return StreamingResponse(empty(), media_type="text/plain; charset=utf-8")

    if body.user_id == "owner":
        cmd = brain.handle_command(text)
        if cmd is not None:
            def one():
                yield cmd
            return StreamingResponse(one(), media_type="text/plain; charset=utf-8")

    images = body.images if body.user_id == "owner" else None
    q = queue.Queue()
    DONE = object()

    def worker():
        try:
            run_turn(text, body.speak, on_piece=q.put,
                     user_id=body.user_id, user_name=body.user_name, images=images)
        except Exception as e:
            q.put(f"\n[error: {e}]")
        finally:
            q.put(DONE)

    threading.Thread(target=worker, daemon=True).start()

    def gen():
        while True:
            item = q.get()
            if item is DONE:
                break
            yield item

    return StreamingResponse(gen(), media_type="text/plain; charset=utf-8")


@app.post("/idle")
def idle():
    """Holo ngomong duluan. Kalau lagi sibuk jawab, lewati aja."""
    if not turn_lock.acquire(blocking=False):
        return {"reply": ""}
    try:
        return {"reply": brain.generate_idle()}
    finally:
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