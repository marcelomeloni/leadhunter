"""Persistência leve de preferências da interface (JSON local, sem backend)."""
import json
import os
from pathlib import Path

APP_DIR_NAME = "DroneLeads"
PREFS_FILE = "prefs.json"

# Preferências novas: valores usados quando a chave ainda não foi gravada.
DEFAULT_PREFS = {
    "auto_move_on_copy": False,
}


def _prefs_path() -> Path:
    base = os.getenv("APPDATA") or os.getenv("XDG_CONFIG_HOME")
    root = Path(base) if base else Path.home() / ".config"
    return root / APP_DIR_NAME / PREFS_FILE


def load_prefs() -> dict:
    try:
        with open(_prefs_path(), "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_prefs(data: dict) -> None:
    try:
        path = _prefs_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    except OSError:
        pass


def get_pref(key: str, default=None):
    data = load_prefs()
    if key in data:
        return data[key]
    if key in DEFAULT_PREFS:
        return DEFAULT_PREFS[key]
    return default


def set_pref(key: str, value) -> None:
    data = load_prefs()
    data[key] = value
    save_prefs(data)
