"""Carga de configuración desde YAML."""
import os
from pathlib import Path

try:
    import yaml
    HAS_YAML = True
except ImportError:
    HAS_YAML = False

DEFAULT_CONFIG = {
    "app": {
        "title": "Job Link to Excel",
        "default_excel": "job_applications.xlsx",
        "request_timeout": 20,
        "max_retries": 3,
        "retry_delay": 2,
        "rate_limit_delay": 3.0,
        "cache_enabled": True,
        "cache_ttl_hours": 24,
        "history_size": 20,
    },
    "headers": [
        "CV", "#", "Opt", "Applied Website", "Status", "Found", "Applied Date", "Job Title",
        "Job Description", "Job Summary", "Responsibilities", "Requirements",
        "Final Company", "Pay/Salary Range", "Pref", "Type", "Location", "Contact",
        "Job Post", "Benefits", "User", "Password", "Expected Salary",
        "Industry", "Next Steps", "Recruiting Company", "Apply Link", "Apply Type",
        "Archived", "Not Selected",
    ],
}


def load_config() -> dict:
    """Carga config desde config.yaml o usa valores por defecto."""
    if not HAS_YAML:
        return DEFAULT_CONFIG.copy()

    config_path = Path(__file__).parent.parent / "config.yaml"
    if not config_path.exists():
        return DEFAULT_CONFIG.copy()

    try:
        with open(config_path, encoding="utf-8") as f:
            cfg = yaml.safe_load(f)
        if cfg:
            # Merge con defaults
            result = DEFAULT_CONFIG.copy()
            if "app" in cfg:
                result["app"].update(cfg["app"])
            if "headers" in cfg:
                result["headers"] = cfg["headers"]
            return result
    except Exception:
        pass
    return DEFAULT_CONFIG.copy()
