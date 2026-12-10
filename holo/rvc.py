import base64
import os
import shutil
import threading

import requests

import holo.config  # noqa: F401

RVC_URL = os.environ.get("RVC_URL", "http://localhost:7897/run")
MODEL = os.environ.get("RVC_MODEL", "holo.pth")
INDEX = os.environ.get("RVC_INDEX", "")
INDEX_DROPDOWN = os.environ.get("RVC_INDEX_DROPDOWN", "")

_lock = threading.Lock()
_loaded = False


def _call(name, data):
    r = requests.post(f"{RVC_URL}/{name}", json={"data": data}, timeout=120)
    r.raise_for_status()
    return r.json()["data"]


def convert(src, dst, transpose=0):
    """Ubah suara di file src jadi suara model, simpan ke dst (wav)."""
    global _loaded
    with _lock:
        try:
            if not _loaded:
                _call("infer_change_voice", [MODEL, 0.33, 0.33])   # load model sekali aja
                _loaded = True

            info, audio = _call("infer_convert", [
                0, os.path.abspath(src), transpose, None, "rmvpe",
                INDEX, INDEX_DROPDOWN, 0.75, 3, 0, 0.25, 0.33,
            ])
            if not audio:
                raise RuntimeError(info)

            if audio.get("is_file"):
                shutil.copy(audio["name"], dst)
            else:
                with open(dst, "wb") as f:
                    f.write(base64.b64decode(audio["data"].split(",", 1)[1]))
            return dst
        except Exception:
            _loaded = False   # kalau RVC di-restart, model di-load ulang
            raise
