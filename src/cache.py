"""Caché local para HTML de páginas ya visitadas."""
import hashlib
import json
import os
import time
from pathlib import Path


def _cache_dir() -> Path:
    d = Path(__file__).parent.parent / ".cache"
    d.mkdir(exist_ok=True)
    return d


def _url_key(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()[:32]


def get(url: str, ttl_hours: float = 24) -> str | None:
    """Obtiene HTML desde caché si existe y no ha expirado."""
    key = _url_key(url)
    path = _cache_dir() / f"{key}.json"
    if not path.exists():
        return None
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        created = data.get("created", 0)
        if time.time() - created > ttl_hours * 3600:
            path.unlink(missing_ok=True)
            return None
        return data.get("html")
    except Exception:
        path.unlink(missing_ok=True)
        return None


def set(url: str, html: str) -> None:
    """Guarda HTML en caché."""
    key = _url_key(url)
    path = _cache_dir() / f"{key}.json"
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"url": url, "html": html, "created": time.time()}, f, ensure_ascii=False)
    except Exception:
        pass
