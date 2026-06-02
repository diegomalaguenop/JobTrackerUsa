"""Utilidades de texto y URL."""
import html as _html
import re
from urllib.parse import parse_qs, urlencode, urlparse, urlsplit, urlunsplit


def safe_text(value: str | None) -> str:
    if not value:
        return ""
    text = _html.unescape(str(value))
    return re.sub(r"\s+", " ", text).strip()


def canonical(value: str | None) -> str:
    return safe_text(value).lower()


def first_non_empty(*values: str | None) -> str:
    for value in values:
        cleaned = safe_text(value)
        if cleaned:
            return cleaned
    return ""


def is_valid_url(url: str) -> bool:
    cleaned = safe_text(url)
    if not cleaned or re.search(r"\s", cleaned):
        return False
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return False
    host = parsed.hostname or ""
    return host == "localhost" or "." in host


_TRACKING_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "fbclid", "gclid", "ref", "refid", "tracking", "trackingid",
    "source", "trk", "trkinfo", "origin", "originalsubdomain",
    "eBP", "rchannel", "rtype", "lid", "midToken", "midSig",
}
_TRACKING_PARAMS = {param.lower() for param in _TRACKING_PARAMS}

_ESSENTIAL_PARAMS = {
    "jk", "id", "jobid", "currentjobid", "gh_jid", "job_id", "vjk",
    "fccid", "position", "pagead",
}


def normalize_job_url(url: str) -> str:
    parts = urlsplit(safe_text(url))
    scheme = parts.scheme.lower()
    netloc = parts.netloc.lower()
    clean_path = re.sub(r"/+$", "", parts.path)

    # Preserve only job-identifying query params; strip tracking/noisy params.
    query_params = parse_qs(parts.query, keep_blank_values=False)
    filtered = {}
    for key, vals in query_params.items():
        key_lower = key.lower()
        if key_lower in _TRACKING_PARAMS:
            continue
        if key_lower.startswith("utm_"):
            continue
        if key_lower not in _ESSENTIAL_PARAMS:
            continue
        filtered[key] = vals[0]  # take first value only

    sorted_query = urlencode(sorted(filtered.items())) if filtered else ""
    return urlunsplit((scheme, netloc, clean_path, sorted_query, ""))


def extract_urls_from_text(text: str) -> list[str]:
    """Extrae URLs válidas de un bloque de texto (una por línea o separadas)."""
    urls = []
    seen = set()
    # Patrón para URLs http(s)
    pattern = r"https?://[^\s<>\"')\]]+"
    for match in re.finditer(pattern, text, re.IGNORECASE):
        raw = match.group(0).rstrip(".,;:!)")
        if raw not in seen and is_valid_url(raw):
            seen.add(raw)
            urls.append(raw)
    return urls
