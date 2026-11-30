"""Google OAuth 2.0 + Google Health API v4 (Pixel Watch / Fitbit) & Google Calendar API v3 client.

Uses only Python standard library (urllib) so it works out of the box on macOS Python 3.9+.
"""

import json
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from backend.config import get_config
from backend.database import (
    delete_oauth_token,
    get_oauth_token,
    save_oauth_token,
    upsert_calendar_events,
    upsert_daily_metrics,
)

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
HEALTH_API_BASE = "https://health.googleapis.com/v4"
CALENDAR_API_BASE = "https://www.googleapis.com/calendar/v3"

GOOGLE_SCOPES = [
    "https://www.googleapis.com/auth/googlehealth.sleep.readonly",
    "https://www.googleapis.com/auth/googlehealth.health_metrics_and_measurements.readonly",
    "https://www.googleapis.com/auth/googlehealth.activity_and_fitness.readonly",
    "https://www.googleapis.com/auth/calendar.readonly",
]

# In-memory CSRF state store for local single-user OAuth flow
_PENDING_STATES: Dict[str, float] = {}


def build_auth_url(request_origin: str = "") -> Tuple[Optional[str], Optional[str]]:
    cfg = get_config(request_origin=request_origin)
    if not cfg["google_client_id"] or not cfg["google_client_secret"]:
        return None, "Missing GOOGLE_CLIENT_ID or GOOGLE_CLIENT_SECRET. Configure them in Settings or .env first."

    state = secrets.token_urlsafe(24)
    _PENDING_STATES[state] = time.time() + 600

    params = {
        "client_id": cfg["google_client_id"],
        "redirect_uri": cfg["google_redirect_uri"],
        "response_type": "code",
        "scope": " ".join(GOOGLE_SCOPES),
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
        "state": state,
    }
    return f"{GOOGLE_AUTH_URL}?{urllib.parse.urlencode(params)}", None


def _http_json(
    url: str,
    method: str = "GET",
    headers: Optional[Dict[str, str]] = None,
    form_data: Optional[Dict[str, str]] = None,
    timeout: int = 20,
) -> Dict[str, Any]:
    req_headers = dict(headers or {})
    data_bytes = None
    if form_data is not None:
        data_bytes = urllib.parse.urlencode(form_data).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/x-www-form-urlencoded")

    req = urllib.request.Request(url, data=data_bytes, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8")
            return json.loads(body) if body else {}
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} from {url}: {err_body[:400]}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Network error calling {url}: {exc.reason}") from exc


def exchange_code_for_tokens(code: str, state: str, request_origin: str = "") -> Dict[str, Any]:
    exp = _PENDING_STATES.pop(state, None)
    if not exp or exp < time.time():
        raise RuntimeError("Invalid or expired OAuth state. Please restart the Google Sign-In flow.")

    cfg = get_config(request_origin=request_origin)
    payload = _http_json(
        GOOGLE_TOKEN_URL,
        method="POST",
        form_data={
            "code": code,
            "client_id": cfg["google_client_id"],
            "client_secret": cfg["google_client_secret"],
            "redirect_uri": cfg["google_redirect_uri"],
            "grant_type": "authorization_code",
        },
    )
    access_token = payload.get("access_token")
    if not access_token:
        raise RuntimeError(f"OAuth token exchange returned no access_token: {payload}")

    expires_in = int(payload.get("expires_in", 3600))
    expires_at = int(time.time()) + expires_in - 60

    # Try to fetch healthUserId from Google Health API identity endpoint
    health_user_id = None
    try:
        ident = _http_json(
            f"{HEALTH_API_BASE}/users/me/identity",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        health_user_id = ident.get("healthUserId") or ident.get("name")
    except Exception:
        health_user_id = None

    save_oauth_token(
        provider="google",
        access_token=access_token,
        refresh_token=payload.get("refresh_token"),
        expires_at=expires_at,
        scope=payload.get("scope", " ".join(GOOGLE_SCOPES)),
        health_user_id=health_user_id,
    )
    return {"connected": True, "health_user_id": health_user_id, "scope": payload.get("scope", "")}


def get_valid_access_token() -> Optional[str]:
    token = get_oauth_token("google")
    if not token:
        return None
    if token.get("expires_at", 0) > int(time.time()):
        return token["access_token"]

    refresh_token = token.get("refresh_token")
    if not refresh_token:
        return None

    cfg = get_config()
    payload = _http_json(
        GOOGLE_TOKEN_URL,
        method="POST",
        form_data={
            "client_id": cfg["google_client_id"],
            "client_secret": cfg["google_client_secret"],
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        },
    )
    new_access = payload.get("access_token")
    if not new_access:
        return None
    expires_at = int(time.time()) + int(payload.get("expires_in", 3600)) - 60
    save_oauth_token(
        provider="google",
        access_token=new_access,
        refresh_token=refresh_token,
        expires_at=expires_at,
        scope=payload.get("scope", token.get("scope", "")),
        health_user_id=token.get("health_user_id"),
    )
    return new_access


def get_connection_status() -> Dict[str, Any]:
    cfg = get_config()
    token = get_oauth_token("google")
    return {
        "oauth_configured": bool(cfg["google_client_id"] and cfg["google_client_secret"]),
        "connected": bool(token and token.get("access_token")),
        "health_user_id": token.get("health_user_id") if token else None,
        "scopes": (token.get("scope", "").split() if token else []),
        "updated_at": token.get("updated_at") if token else None,
    }


def disconnect_google() -> None:
    delete_oauth_token("google")


def _extract_date_from_point(point: Dict[str, Any]) -> Optional[str]:
    for key in ("date", "startTime", "endTime", "timestamp", "time"):
        val = point.get(key)
        if isinstance(val, str) and len(val) >= 10:
            return val[:10]
        if isinstance(val, dict) and "year" in val and "month" in val and "day" in val:
            return f"{val['year']:04d}-{val['month']:02d}-{val['day']:02d}"
    interval = point.get("interval") or {}
    if isinstance(interval, dict):
        for key in ("startTime", "endTime"):
            val = interval.get(key)
            if isinstance(val, str) and len(val) >= 10:
                return val[:10]
    return None


def _extract_numeric(obj: Any, candidates: Tuple[str, ...]) -> Optional[float]:
    if not isinstance(obj, dict):
        return None
    for k in candidates:
        val = obj.get(k)
        if isinstance(val, (int, float)):
            return float(val)
        if isinstance(val, dict):
            nested = _extract_numeric(val, ("value", "beatsPerMinute", "milliseconds", "count", "celsius", "score"))
            if nested is not None:
                return nested
    return None


def sync_google_health_and_calendar(days: int = 30) -> Dict[str, Any]:
    """Pull Pixel Watch metrics from Google Health API v4 and schedule from Google Calendar API v3."""
    access_token = get_valid_access_token()
    if not access_token:
        raise RuntimeError("Not connected to Google OAuth. Click 'Connect Google' in Settings first.")

    headers = {"Authorization": f"Bearer {access_token}", "Accept": "application/json"}
    end_dt = datetime.now(timezone.utc)
    start_dt = end_dt - timedelta(days=days)
    start_iso = start_dt.strftime("%Y-%m-%dT00:00:00Z")
    end_iso = (end_dt + timedelta(days=1)).strftime("%Y-%m-%dT23:59:59Z")

    daily_map: Dict[str, Dict[str, Any]] = {}
    warnings: List[str] = []

    def _ensure_day(d: str) -> Dict[str, Any]:
        if d not in daily_map:
            daily_map[d] = {"date": d, "source": "google_health"}
        return daily_map[d]

    data_types = [
        ("sleep", "sleep"),
        ("daily-resting-heart-rate", "resting_hr"),
        ("daily-heart-rate-variability", "hrv_rmssd"),
        ("breathing-rate", "breathing_rate"),
        ("skin-temperature", "skin_temp_delta"),
        ("steps", "steps"),
        ("active-zone-minutes", "active_zone_min"),
    ]

    for api_type, field in data_types:
        url = (
            f"{HEALTH_API_BASE}/users/me/dataTypes/{api_type}/dataPoints"
            f"?startTime={urllib.parse.quote(start_iso)}&endTime={urllib.parse.quote(end_iso)}"
        )
        try:
            payload = _http_json(url, headers=headers)
            points = payload.get("dataPoints") or payload.get("items") or []
            for pt in points:
                d = _extract_date_from_point(pt)
                if not d:
                    continue
                row = _ensure_day(d)
                if api_type == "sleep":
                    dur = _extract_numeric(pt, ("durationMinutes", "totalMinutesAsleep", "duration"))
                    if dur is not None:
                        row["sleep_duration_min"] = int(dur)
                    score = _extract_numeric(pt, ("sleepScore", "score"))
                    if score is not None:
                        row["sleep_score"] = int(score)
                    if isinstance(pt.get("startTime"), str) and "T" in pt["startTime"]:
                        row["bedtime"] = pt["startTime"].split("T")[1][:5]
                    if isinstance(pt.get("endTime"), str) and "T" in pt["endTime"]:
                        row["wake_time"] = pt["endTime"].split("T")[1][:5]
                else:
                    val = _extract_numeric(
                        pt,
                        (
                            "value",
                            "beatsPerMinute",
                            "dailyRmssd",
                            "rmssd",
                            "breathsPerMinute",
                            "relativeTemperatureCelsius",
                            "steps",
                            "count",
                            "totalMinutes",
                        ),
                    )
                    if val is not None:
                        if field in ("steps", "active_zone_min"):
                            row[field] = int((row.get(field) or 0) + val)
                        else:
                            row[field] = round(val, 2)
        except Exception as exc:
            warnings.append(f"{api_type}: {exc}")

    synced_metrics = 0
    if daily_map:
        synced_metrics = upsert_daily_metrics(list(daily_map.values()))

    # Fetch Google Calendar events (past `days` + next 2 days for upcoming briefings)
    cal_end_iso = (end_dt + timedelta(days=2)).strftime("%Y-%m-%dT23:59:59Z")
    cal_url = (
        f"{CALENDAR_API_BASE}/calendars/primary/events"
        f"?timeMin={urllib.parse.quote(start_iso)}"
        f"&timeMax={urllib.parse.quote(cal_end_iso)}"
        f"&singleEvents=true&orderBy=startTime&maxResults=250"
    )
    synced_events = 0
    try:
        cal_payload = _http_json(cal_url, headers=headers)
        cal_items = cal_payload.get("items") or []
        parsed_events: List[Dict[str, Any]] = []
        for item in cal_items:
            start_raw = (item.get("start") or {}).get("dateTime")
            end_raw = (item.get("end") or {}).get("dateTime")
            if not start_raw or "T" not in start_raw:
                continue
            d = start_raw[:10]
            st = start_raw.split("T")[1][:5]
            et = end_raw.split("T")[1][:5] if (end_raw and "T" in end_raw) else st
            title = item.get("summary") or "Untitled Event"
            low = title.lower()
            if any(k in low for k in ("run", "gym", "workout", "yoga", "swim", "strength", "exercise")):
                cat = "workout"
            elif any(k in low for k in ("flight", "airport", "train", "travel")):
                cat = "travel"
            elif int(et[:2]) >= 21:
                cat = "late_work"
            else:
                cat = "work"
            parsed_events.append(
                {
                    "id": f"gcal-{item.get('id', secrets.token_hex(6))}",
                    "date": d,
                    "title": title,
                    "start_time": st,
                    "end_time": et,
                    "category": cat,
                    "source": "google_calendar",
                }
            )
        if parsed_events:
            synced_events = upsert_calendar_events(parsed_events)
    except Exception as exc:
        warnings.append(f"google_calendar: {exc}")

    return {
        "synced_days": synced_metrics,
        "synced_events": synced_events,
        "warnings": warnings,
    }
