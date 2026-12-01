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
    clear_demo_data,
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

HEALTH_SCOPES = [
    "https://www.googleapis.com/auth/googlehealth.sleep.readonly",
    "https://www.googleapis.com/auth/googlehealth.health_metrics_and_measurements.readonly",
    "https://www.googleapis.com/auth/googlehealth.activity_and_fitness.readonly",
    "https://www.googleapis.com/auth/googlehealth.settings.readonly",
]

CALENDAR_SCOPES = [
    "https://www.googleapis.com/auth/calendar.readonly",
]

# In-memory CSRF state store: state -> (expires_at, provider)
_PENDING_STATES: Dict[str, Tuple[float, str]] = {}


def build_auth_url(provider: str = "google_health", request_origin: str = "") -> Tuple[Optional[str], Optional[str]]:
    cfg = get_config(request_origin=request_origin)
    if not cfg["google_client_id"] or not cfg["google_client_secret"]:
        return None, "Missing GOOGLE_CLIENT_ID or GOOGLE_CLIENT_SECRET. Configure them in Settings or .env first."

    if provider not in ("google_health", "google_calendar"):
        provider = "google_health"

    scopes = HEALTH_SCOPES if provider == "google_health" else CALENDAR_SCOPES
    state = secrets.token_urlsafe(24)
    _PENDING_STATES[state] = (time.time() + 600, provider)

    # IMPORTANT: Do NOT set include_granted_scopes=true — Google Health API rejects tokens
    # that contain any non-Health scope (like calendar.readonly) with DISALLOWED_OAUTH_SCOPES.
    params = {
        "client_id": cfg["google_client_id"],
        "redirect_uri": cfg["google_redirect_uri"],
        "response_type": "code",
        "scope": " ".join(scopes),
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "false",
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
    state_entry = _PENDING_STATES.pop(state, None)
    if not state_entry or state_entry[0] < time.time():
        raise RuntimeError("Invalid or expired OAuth state. Please restart the Google Sign-In flow.")
    provider = state_entry[1]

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

    # Try to fetch healthUserId from Google Health API identity endpoint (only for Health token)
    health_user_id = None
    if provider == "google_health":
        try:
            ident = _http_json(
                f"{HEALTH_API_BASE}/users/me/identity",
                headers={"Authorization": f"Bearer {access_token}"},
            )
            health_user_id = ident.get("healthUserId") or ident.get("name")
        except Exception:
            health_user_id = None

    default_scopes = HEALTH_SCOPES if provider == "google_health" else CALENDAR_SCOPES
    save_oauth_token(
        provider=provider,
        access_token=access_token,
        refresh_token=payload.get("refresh_token"),
        expires_at=expires_at,
        scope=payload.get("scope", " ".join(default_scopes)),
        health_user_id=health_user_id,
    )
    return {"connected": True, "provider": provider, "health_user_id": health_user_id, "scope": payload.get("scope", "")}


def get_valid_access_token(provider: str = "google_health") -> Optional[str]:
    token = get_oauth_token(provider)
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
        provider=provider,
        access_token=new_access,
        refresh_token=refresh_token,
        expires_at=expires_at,
        scope=payload.get("scope", token.get("scope", "")),
        health_user_id=token.get("health_user_id"),
    )
    return new_access


def get_connection_status() -> Dict[str, Any]:
    cfg = get_config()
    health_tok = get_oauth_token("google_health")
    cal_tok = get_oauth_token("google_calendar")
    health_connected = bool(health_tok and health_tok.get("access_token"))
    cal_connected = bool(cal_tok and cal_tok.get("access_token"))
    return {
        "oauth_configured": bool(cfg["google_client_id"] and cfg["google_client_secret"]),
        "connected": health_connected or cal_connected,
        "health_connected": health_connected,
        "calendar_connected": cal_connected,
        "health_user_id": health_tok.get("health_user_id") if health_tok else None,
        "scopes": (health_tok.get("scope", "").split() if health_tok else [])
        + (cal_tok.get("scope", "").split() if cal_tok else []),
        "updated_at": (health_tok or cal_tok or {}).get("updated_at"),
    }


def disconnect_google() -> None:
    delete_oauth_token("google")
    delete_oauth_token("google_health")
    delete_oauth_token("google_calendar")


def _kebab_to_camel(s: str) -> str:
    parts = s.split("-")
    return parts[0] + "".join(p.capitalize() for p in parts[1:])


def _kebab_to_snake(s: str) -> str:
    return s.replace("-", "_")


def _parse_iso_dt(ts: Optional[str]) -> Optional[datetime]:
    if not ts or not isinstance(ts, str):
        return None
    try:
        cleaned = ts.replace("Z", "+00:00")
        return datetime.fromisoformat(cleaned)
    except ValueError:
        return None


def _extract_date_from_point(point: Dict[str, Any], payload_obj: Optional[Dict[str, Any]] = None) -> Optional[str]:
    sources = [payload_obj, point, point.get("interval"), (payload_obj or {}).get("interval")]
    for src in sources:
        if not isinstance(src, dict):
            continue
        for key in ("date", "civilDate", "endTime", "startTime", "civilEndTime", "civilStartTime", "timestamp", "time"):
            val = src.get(key)
            if isinstance(val, str) and len(val) >= 10:
                return val[:10]
            if isinstance(val, dict) and "year" in val and "month" in val and "day" in val:
                return f"{int(val['year']):04d}-{int(val['month']):02d}-{int(val['day']):02d}"
    return None


def _to_float(val: Any) -> Optional[float]:
    if isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, str):
        try:
            return float(val.strip())
        except ValueError:
            return None
    return None


def _extract_numeric(obj: Any, candidates: Tuple[str, ...]) -> Optional[float]:
    if not isinstance(obj, dict):
        return None
    for k in candidates:
        if k in obj:
            num = _to_float(obj[k])
            if num is not None:
                return num
            if isinstance(obj[k], dict):
                nested = _extract_numeric(
                    obj[k],
                    ("value", "beatsPerMinute", "milliseconds", "count", "celsius", "score", "rmssd", "dailyRmssd"),
                )
                if nested is not None:
                    return nested
    # Fallback: scan any single numeric leaf inside the union object
    for k, v in obj.items():
        if k in ("startTime", "endTime", "startUtcOffset", "endUtcOffset", "date"):
            continue
        num = _to_float(v)
        if num is not None:
            return num
    return None


def _fetch_health_datapoints(
    api_type: str,
    headers: Dict[str, str],
    start_iso: str,
    max_pages: int = 3,
) -> List[Dict[str, Any]]:
    """Fetch Google Health API v4 dataPoints using AIP-160 filter, falling back to unfiltered pagination."""
    snake = _kebab_to_snake(api_type)
    filter_expr = f'{snake}.interval.start_time >= "{start_iso}"'
    candidate_urls = [
        f"{HEALTH_API_BASE}/users/me/dataTypes/{api_type}/dataPoints:reconcile?pageSize=1000&filter={urllib.parse.quote(filter_expr)}",
        f"{HEALTH_API_BASE}/users/me/dataTypes/{api_type}/dataPoints?pageSize=1000&filter={urllib.parse.quote(filter_expr)}",
        f"{HEALTH_API_BASE}/users/me/dataTypes/{api_type}/dataPoints?pageSize=1000",
    ]

    last_err: Optional[Exception] = None
    for base_url in candidate_urls:
        try:
            points: List[Dict[str, Any]] = []
            page_token = None
            for _ in range(max_pages):
                url = f"{base_url}&pageToken={urllib.parse.quote(page_token)}" if page_token else base_url
                payload = _http_json(url, headers=headers)
                batch = payload.get("dataPoints") or payload.get("items") or []
                points.extend(batch)
                page_token = payload.get("nextPageToken")
                if not page_token:
                    break
            return points
        except Exception as exc:
            last_err = exc
            # If 403/401, don't retry other URLs for the same data type
            if "HTTP 401" in str(exc) or "HTTP 403" in str(exc):
                raise
            continue

    if last_err:
        raise last_err
    return []


def sync_google_health_and_calendar(days: int = 30) -> Dict[str, Any]:
    """Pull Pixel Watch metrics from Google Health API v4 and schedule from Google Calendar API v3."""
    health_token = get_valid_access_token("google_health")
    cal_token = get_valid_access_token("google_calendar")
    if not health_token and not cal_token:
        raise RuntimeError("Not connected. Open Settings & OAuth and click 'Connect Pixel Watch (Google Health)'.")

    end_dt = datetime.now(timezone.utc)
    start_dt = end_dt - timedelta(days=days)
    start_date_str = start_dt.strftime("%Y-%m-%d")
    start_iso = start_dt.strftime("%Y-%m-%dT00:00:00Z")

    daily_map: Dict[str, Dict[str, Any]] = {}
    warnings: List[str] = []
    fetched_counts: Dict[str, int] = {}

    def _ensure_day(d: str) -> Dict[str, Any]:
        if d not in daily_map:
            daily_map[d] = {"date": d, "source": "google_health"}
        return daily_map[d]

    data_types = [
        ("sleep", "sleep"),
        ("daily-resting-heart-rate", "resting_hr"),
        ("daily-heart-rate-variability", "hrv_rmssd"),
        ("daily-respiratory-rate", "breathing_rate"),
        ("daily-skin-temperature", "skin_temp_delta"),
        ("steps", "steps"),
        ("active-zone-minutes", "active_zone_min"),
    ]

    if health_token:
        headers = {"Authorization": f"Bearer {health_token}", "Accept": "application/json"}
    else:
        headers = {}
        data_types = []
        warnings.append("Pixel Watch (Google Health) is not connected yet.")

    for api_type, field in data_types:
        camel = _kebab_to_camel(api_type)
        try:
            points = _fetch_health_datapoints(api_type, headers, start_iso)
            fetched_counts[api_type] = len(points)
            for pt in points:
                union = pt.get(camel) if isinstance(pt.get(camel), dict) else pt
                d = _extract_date_from_point(pt, union if union is not pt else None)
                if not d or d < start_date_str:
                    continue
                row = _ensure_day(d)

                if api_type == "sleep":
                    st_raw = union.get("startTime") or (pt.get("interval") or {}).get("startTime")
                    et_raw = union.get("endTime") or (pt.get("interval") or {}).get("endTime")
                    st_dt = _parse_iso_dt(st_raw)
                    et_dt = _parse_iso_dt(et_raw)
                    if st_dt:
                        row["bedtime"] = st_dt.strftime("%H:%M")
                    if et_dt:
                        row["wake_time"] = et_dt.strftime("%H:%M")

                    # Compute stage durations from sleep.stages if present
                    stages = union.get("stages") or []
                    deep = rem = light = awake = awakenings = 0
                    for sg in stages:
                        s_dt = _parse_iso_dt(sg.get("startTime"))
                        e_dt = _parse_iso_dt(sg.get("endTime"))
                        if not s_dt or not e_dt:
                            continue
                        mins = max(0, int(round((e_dt - s_dt).total_seconds() / 60.0)))
                        kind = str(sg.get("stage") or sg.get("type") or "").upper()
                        if "DEEP" in kind:
                            deep += mins
                        elif "REM" in kind:
                            rem += mins
                        elif "LIGHT" in kind or "SLEEP" in kind:
                            light += mins
                        elif "AWAKE" in kind or "OUT_OF_BED" in kind:
                            awake += mins
                            awakenings += 1

                    if deep + rem + light > 0:
                        row["deep_sleep_min"] = deep
                        row["rem_sleep_min"] = rem
                        row["light_sleep_min"] = light
                        row["awake_min"] = awake
                        row["sleep_awakenings"] = awakenings
                        row["sleep_duration_min"] = deep + rem + light
                    elif st_dt and et_dt:
                        total_min = max(0, int(round((et_dt - st_dt).total_seconds() / 60.0)))
                        row["sleep_duration_min"] = total_min

                    score = _extract_numeric(union, ("sleepScore", "score"))
                    if score is not None:
                        row["sleep_score"] = int(round(score))
                else:
                    val = _extract_numeric(
                        union,
                        (
                            "beatsPerMinute",
                            "dailyRmssd",
                            "rmssd",
                            "breathsPerMinute",
                            "relativeTemperatureCelsius",
                            "temperatureDeltaCelsius",
                            "count",
                            "steps",
                            "totalMinutes",
                            "activeZoneMinutes",
                            "value",
                        ),
                    )
                    if val is not None:
                        if field in ("steps", "active_zone_min"):
                            row[field] = int((row.get(field) or 0) + round(val))
                        else:
                            row[field] = round(val, 2)
        except Exception as exc:
            warnings.append(f"{api_type}: {exc}")

    # Compute derived sleep_score & readiness_score for days where Google Health doesn't emit them directly
    for row in daily_map.values():
        dur = row.get("sleep_duration_min")
        if row.get("sleep_score") is None and dur:
            deep = row.get("deep_sleep_min") or 0
            rem = row.get("rem_sleep_min") or 0
            awakenings = row.get("sleep_awakenings") or 1
            dur_comp = min(45.0, (dur / 450.0) * 45.0)
            stage_comp = min(30.0, ((deep + rem) / max(1, dur)) * 68.0) if (deep + rem) else 22.0
            rest_comp = max(5.0, 25.0 - awakenings * 3.0)
            row["sleep_score"] = int(round(max(40, min(98, dur_comp + stage_comp + rest_comp))))

        if row.get("readiness_score") is None and (row.get("sleep_score") or row.get("hrv_rmssd") or row.get("resting_hr")):
            s_sc = row.get("sleep_score") or 75
            hrv = row.get("hrv_rmssd") or 55.0
            rhr = row.get("resting_hr") or 60.0
            readiness = 0.45 * s_sc + 0.30 * min(100, max(25, (hrv / 65.0) * 82)) + 0.25 * min(100, max(25, (72.0 - rhr) * 6.5))
            row["readiness_score"] = int(round(max(30, min(98, readiness))))

    synced_metrics = 0
    if daily_map:
        # Replace demo dataset with real Google Health data
        clear_demo_data()
        synced_metrics = upsert_daily_metrics(list(daily_map.values()))

    # Fetch Google Calendar events (past `days` + next 2 days for upcoming briefings)
    synced_events = 0
    if cal_token:
        cal_headers = {"Authorization": f"Bearer {cal_token}", "Accept": "application/json"}
        cal_end_iso = (end_dt + timedelta(days=2)).strftime("%Y-%m-%dT23:59:59Z")
        cal_url = (
            f"{CALENDAR_API_BASE}/calendars/primary/events"
            f"?timeMin={urllib.parse.quote(start_iso)}"
            f"&timeMax={urllib.parse.quote(cal_end_iso)}"
            f"&singleEvents=true&orderBy=startTime&maxResults=250"
        )
        try:
            cal_payload = _http_json(cal_url, headers=cal_headers)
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
        "fetched_counts": fetched_counts,
        "warnings": warnings,
    }
