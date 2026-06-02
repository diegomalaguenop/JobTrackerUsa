"""Historial de URLs utilizadas."""
import json
from pathlib import Path


def _history_path() -> Path:
    return Path(__file__).parent.parent / ".url_history.json"


def load_history(max_size: int = 20) -> list[str]:
    """Carga historial de URLs recientes."""
    path = _history_path()
    if not path.exists():
        return []
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        urls = data.get("urls", [])
        return urls[:max_size] if isinstance(urls, list) else []
    except Exception:
        return []


def save_history(urls: list[str], max_size: int = 20) -> None:
    """Guarda historial de URLs."""
    path = _history_path()
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"urls": urls[:max_size]}, f, ensure_ascii=False)
    except Exception:
        pass


def add_to_history(url: str, existing: list[str], max_size: int = 20) -> list[str]:
    """Añade URL al historial (al inicio) y devuelve la lista actualizada."""
    cleaned = [u for u in existing if u and u != url]
    new_list = [url] + cleaned
    save_history(new_list, max_size)
    return new_list[:max_size]
