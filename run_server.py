"""Jalankan Brain Server (FastAPI + Uvicorn)."""
import os
import uvicorn

import holo.config  # noqa: F401

if __name__ == "__main__":
    host = os.environ.get("BRAIN_HOST", "127.0.0.1")
    port = int(os.environ.get("BRAIN_PORT", "8000"))
    uvicorn.run("holo.brain_server:app", host=host, port=port)
