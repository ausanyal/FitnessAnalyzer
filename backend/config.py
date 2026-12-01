"""Configuration loader for HealthTracker.

Loads settings from environment variables, a local .env file, and
data/settings.json (which can be edited from the dashboard Settings dialog).
"""

import json
import os
from pathlib import Path
from typing import Any, Dict

from backend.gcs_store import download_file as gcs_download_file
from backend.gcs_store import upload_file as gcs_upload_file

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
FRONTEND_DIR = ROOT_DIR / "frontend"
DB_PATH = DATA_DIR / "healthtracker.db"
SETTINGS_PATH = DATA_DIR / "settings.json"
ENV_PATH = ROOT_DIR / ".env"

DEFAULT_MODEL = "gemini-4-hydrogen"


def _load_dotenv() -> None:
    """Minimal .env parser so no third-party dependency is required."""
    if not ENV_PATH.exists():
        return
    for raw_line in ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


_load_dotenv()


def ensure_data_dir() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)


_SETTINGS_BOOTSTRAPPED = False


def load_saved_settings() -> Dict[str, Any]:
    global _SETTINGS_BOOTSTRAPPED
    ensure_data_dir()
    if not _SETTINGS_BOOTSTRAPPED:
        _SETTINGS_BOOTSTRAPPED = True
        if not SETTINGS_PATH.exists():
            gcs_download_file("settings.json", SETTINGS_PATH)
    if not SETTINGS_PATH.exists():
        return {}
    try:
        return json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def save_settings(updates: Dict[str, Any]) -> Dict[str, Any]:
    ensure_data_dir()
    current = load_saved_settings()
    allowed_keys = {
        "google_client_id",
        "google_client_secret",
        "google_redirect_uri",
        "gemini_api_key",
        "gemini_model",
        "target_bedtime",
        "target_sleep_hours",
        "target_steps",
        "timezone",
        "data_mode",
    }
    for key, value in updates.items():
        if key in allowed_keys and value is not None:
            current[key] = value
    SETTINGS_PATH.write_text(json.dumps(current, indent=2), encoding="utf-8")
    gcs_upload_file("settings.json", SETTINGS_PATH, content_type="application/json")
    return current


def get_config(request_origin: str = "") -> Dict[str, Any]:
    saved = load_saved_settings()
    is_cloud_run = bool(os.environ.get("K_SERVICE"))
    host = os.environ.get("HOST", "0.0.0.0" if is_cloud_run else "127.0.0.1")
    port = int(os.environ.get("PORT", "8080" if is_cloud_run else "8765"))
    default_redirect = (
        f"{request_origin.rstrip('/')}/auth/google/callback"
        if request_origin
        else f"http://{host}:{port}/auth/google/callback"
    )
    return {
        "host": host,
        "port": port,
        "google_client_id": saved.get("google_client_id") or os.environ.get("GOOGLE_CLIENT_ID", ""),
        "google_client_secret": saved.get("google_client_secret") or os.environ.get("GOOGLE_CLIENT_SECRET", ""),
        "google_redirect_uri": saved.get("google_redirect_uri") or os.environ.get("GOOGLE_REDIRECT_URI") or default_redirect,
        "gemini_api_key": saved.get("gemini_api_key") or os.environ.get("GEMINI_API_KEY", ""),
        "gemini_model": saved.get("gemini_model") or os.environ.get("GEMINI_MODEL", DEFAULT_MODEL),
        "target_bedtime": saved.get("target_bedtime", "23:00"),
        "target_sleep_hours": float(saved.get("target_sleep_hours", 7.5)),
        "target_steps": int(saved.get("target_steps", 9000)),
        "timezone": saved.get("timezone", "Local"),
        "data_mode": saved.get("data_mode", "demo"),
    }


def get_public_config(request_origin: str = "") -> Dict[str, Any]:
    """Return config safe to send to the browser (masks secrets)."""
    cfg = get_config(request_origin=request_origin)
    return {
        "google_client_id": cfg["google_client_id"],
        "has_google_client_secret": bool(cfg["google_client_secret"]),
        "google_redirect_uri": cfg["google_redirect_uri"],
        "has_gemini_api_key": bool(cfg["gemini_api_key"]),
        "gemini_model": cfg["gemini_model"],
        "target_bedtime": cfg["target_bedtime"],
        "target_sleep_hours": cfg["target_sleep_hours"],
        "target_steps": cfg["target_steps"],
        "timezone": cfg["timezone"],
        "data_mode": cfg["data_mode"],
    }
