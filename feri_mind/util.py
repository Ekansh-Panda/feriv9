import datetime
import json
import logging
import os
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
WORKSPACE_DIR = ROOT_DIR / "workspace"
CHARTER_DIR = ROOT_DIR / "charter"
LOGS_DIR = ROOT_DIR / "logs"
CONFIG_PATH = ROOT_DIR / "config.json"


def now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def append_jsonl(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")
        f.flush()
        os.fsync(f.fileno())


def load_config(path: Path | None = None) -> dict:
    cfg_path = path or CONFIG_PATH
    defaults = {
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
        "api_key_env": "FERI_API_KEY",
        "provider": "auto",
        "max_tokens": 700,
        "temperature": 0.7,
        "max_steps": 8,
        "daily_token_cap": 60000,
        "price_per_mtok": 0.3,
        "user_name": "Ekansh",
        "recall_top_k": 6,
        "recall_token_budget": 1200,
    }
    try:
        raw = cfg_path.read_text(encoding="utf-8")
        loaded = json.loads(raw)
        if isinstance(loaded, dict):
            defaults.update(loaded)
    except Exception:
        pass
    return defaults


def setup_logging() -> logging.Logger:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("feri_mind")
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")

    fh = logging.FileHandler(LOGS_DIR / "feri.log", encoding="utf-8")
    fh.setFormatter(fmt)
    logger.addHandler(fh)

    sh = logging.StreamHandler()  # defaults to sys.stderr
    sh.setFormatter(fmt)
    logger.addHandler(sh)
    return logger
