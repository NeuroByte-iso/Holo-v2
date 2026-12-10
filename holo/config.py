"""Loader .env dan helper konfigurasi terpusat untuk Holo."""
import os

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT_DIR, "data")
ENV_PATH = os.path.join(ROOT_DIR, ".env")


def load_dotenv(path=ENV_PATH):
    if not os.path.exists(path):
        return
    with open(path, "r", encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            if key.startswith("export "):
                key = key[7:].strip()
            val = val.strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
                val = val[1:-1]
            if key and val != "":
                os.environ.setdefault(key, val)


def env_bool(name, default=False):
    val = os.environ.get(name)
    if val is None or val.strip() == "":
        return default
    return val.strip().lower() in ("1", "true", "yes", "on")


def env_int(name, default=0):
    val = os.environ.get(name)
    if val is None or val.strip() == "":
        return default
    return int(val.strip())


def env_int_set(name):
    val = os.environ.get(name, "").strip()
    if not val:
        return set()
    return {int(x.strip()) for x in val.split(",") if x.strip()}


def data_path(*parts):
    os.makedirs(DATA_DIR, exist_ok=True)
    return os.path.join(DATA_DIR, *parts)


load_dotenv()
