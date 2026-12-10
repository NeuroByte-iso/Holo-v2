import queue
import threading

from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from holo import brain

app = FastAPI()
turn_lock = threading.Lock() 


class ChatIn(BaseModel):
    text: str
    source: str = "unknown"
    speak: bool = False
    user_id: str = "owner"
    user_name: str = ""


def run_turn(text, speak, on_piece=None, user_id="owner", user_name=""):
    with turn_lock:
        return brain.generate_reply(text, on_piece=on_piece, speak_out=speak,
                                    user_id=user_id, user_name=user_name)


@app.post("/chat")
def chat(body: ChatIn):
    text = body.text.strip()
    if not text:
        return {"reply": ""}
    if body.user_id == "owner":                     # command jadwal cuma buat lo
        cmd = brain.handle_command(text)
        if cmd is not None:
            return {"reply": cmd}
    return {"reply": run_turn(text, body.speak, user_id=body.user_id, user_name=body.user_name)}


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

    q = queue.Queue()
    DONE = object()

    def worker():
        try:
            run_turn(text, body.speak, on_piece=q.put,
                     user_id=body.user_id, user_name=body.user_name)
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