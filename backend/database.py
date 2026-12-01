"""SQLite persistence layer for Pixel Watch metrics, calendar events, and AI coach state."""

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from backend.config import DB_PATH, ensure_data_dir
from backend.gcs_store import download_file as gcs_download_file
from backend.gcs_store import upload_file as gcs_upload_file


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


@contextmanager
def get_conn(db_path: Optional[Path] = None, sync_gcs: bool = False) -> Iterator[sqlite3.Connection]:
    ensure_data_dir()
    path = db_path or DB_PATH
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()
    if sync_gcs and db_path is None:
        gcs_upload_file("healthtracker.db", DB_PATH)


def init_db(db_path: Optional[Path] = None) -> None:
    ensure_data_dir()
    if db_path is None and not DB_PATH.exists():
        gcs_download_file("healthtracker.db", DB_PATH)
    with get_conn(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS daily_metrics (
                date TEXT PRIMARY KEY,
                source TEXT NOT NULL DEFAULT 'demo',
                readiness_score INTEGER,
                sleep_score INTEGER,
                sleep_duration_min INTEGER,
                deep_sleep_min INTEGER,
                rem_sleep_min INTEGER,
                light_sleep_min INTEGER,
                awake_min INTEGER,
                bedtime TEXT,
                wake_time TEXT,
                sleep_awakenings INTEGER,
                resting_hr REAL,
                hrv_rmssd REAL,
                breathing_rate REAL,
                skin_temp_delta REAL,
                steps INTEGER,
                active_zone_min INTEGER,
                calories INTEGER,
                notes TEXT,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS calendar_events (
                id TEXT PRIMARY KEY,
                date TEXT NOT NULL,
                title TEXT NOT NULL,
                start_time TEXT NOT NULL,
                end_time TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT 'general',
                source TEXT NOT NULL DEFAULT 'demo'
            );

            CREATE INDEX IF NOT EXISTS idx_calendar_date ON calendar_events(date);

            CREATE TABLE IF NOT EXISTS experiments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                hypothesis TEXT NOT NULL,
                start_date TEXT NOT NULL,
                end_date TEXT,
                status TEXT NOT NULL DEFAULT 'active',
                target_metric TEXT NOT NULL DEFAULT 'sleep_score',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS briefings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                date TEXT NOT NULL,
                kind TEXT NOT NULL,
                model TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS chat_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                interaction_id TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS oauth_tokens (
                provider TEXT PRIMARY KEY,
                access_token TEXT NOT NULL,
                refresh_token TEXT,
                expires_at INTEGER,
                scope TEXT,
                health_user_id TEXT,
                updated_at TEXT NOT NULL
            );
            """
        )


def upsert_daily_metrics(rows: List[Dict[str, Any]], db_path: Optional[Path] = None) -> int:
    now = _utc_now()
    with get_conn(db_path, sync_gcs=True) as conn:
        for row in rows:
            conn.execute(
                """
                INSERT INTO daily_metrics (
                    date, source, readiness_score, sleep_score, sleep_duration_min,
                    deep_sleep_min, rem_sleep_min, light_sleep_min, awake_min,
                    bedtime, wake_time, sleep_awakenings, resting_hr, hrv_rmssd,
                    breathing_rate, skin_temp_delta, steps, active_zone_min,
                    calories, notes, updated_at
                ) VALUES (
                    :date, :source, :readiness_score, :sleep_score, :sleep_duration_min,
                    :deep_sleep_min, :rem_sleep_min, :light_sleep_min, :awake_min,
                    :bedtime, :wake_time, :sleep_awakenings, :resting_hr, :hrv_rmssd,
                    :breathing_rate, :skin_temp_delta, :steps, :active_zone_min,
                    :calories, :notes, :updated_at
                )
                ON CONFLICT(date) DO UPDATE SET
                    source=excluded.source,
                    readiness_score=COALESCE(excluded.readiness_score, daily_metrics.readiness_score),
                    sleep_score=COALESCE(excluded.sleep_score, daily_metrics.sleep_score),
                    sleep_duration_min=COALESCE(excluded.sleep_duration_min, daily_metrics.sleep_duration_min),
                    deep_sleep_min=COALESCE(excluded.deep_sleep_min, daily_metrics.deep_sleep_min),
                    rem_sleep_min=COALESCE(excluded.rem_sleep_min, daily_metrics.rem_sleep_min),
                    light_sleep_min=COALESCE(excluded.light_sleep_min, daily_metrics.light_sleep_min),
                    awake_min=COALESCE(excluded.awake_min, daily_metrics.awake_min),
                    bedtime=COALESCE(excluded.bedtime, daily_metrics.bedtime),
                    wake_time=COALESCE(excluded.wake_time, daily_metrics.wake_time),
                    sleep_awakenings=COALESCE(excluded.sleep_awakenings, daily_metrics.sleep_awakenings),
                    resting_hr=COALESCE(excluded.resting_hr, daily_metrics.resting_hr),
                    hrv_rmssd=COALESCE(excluded.hrv_rmssd, daily_metrics.hrv_rmssd),
                    breathing_rate=COALESCE(excluded.breathing_rate, daily_metrics.breathing_rate),
                    skin_temp_delta=COALESCE(excluded.skin_temp_delta, daily_metrics.skin_temp_delta),
                    steps=COALESCE(excluded.steps, daily_metrics.steps),
                    active_zone_min=COALESCE(excluded.active_zone_min, daily_metrics.active_zone_min),
                    calories=COALESCE(excluded.calories, daily_metrics.calories),
                    notes=COALESCE(excluded.notes, daily_metrics.notes),
                    updated_at=excluded.updated_at
                """,
                {
                    "date": row["date"],
                    "source": row.get("source", "demo"),
                    "readiness_score": row.get("readiness_score"),
                    "sleep_score": row.get("sleep_score"),
                    "sleep_duration_min": row.get("sleep_duration_min"),
                    "deep_sleep_min": row.get("deep_sleep_min"),
                    "rem_sleep_min": row.get("rem_sleep_min"),
                    "light_sleep_min": row.get("light_sleep_min"),
                    "awake_min": row.get("awake_min"),
                    "bedtime": row.get("bedtime"),
                    "wake_time": row.get("wake_time"),
                    "sleep_awakenings": row.get("sleep_awakenings"),
                    "resting_hr": row.get("resting_hr"),
                    "hrv_rmssd": row.get("hrv_rmssd"),
                    "breathing_rate": row.get("breathing_rate"),
                    "skin_temp_delta": row.get("skin_temp_delta"),
                    "steps": row.get("steps"),
                    "active_zone_min": row.get("active_zone_min"),
                    "calories": row.get("calories"),
                    "notes": row.get("notes"),
                    "updated_at": now,
                },
            )
    return len(rows)


def get_daily_metrics(days: int = 30, source: Optional[str] = None, db_path: Optional[Path] = None) -> List[Dict[str, Any]]:
    with get_conn(db_path) as conn:
        if source:
            cur = conn.execute(
                "SELECT * FROM daily_metrics WHERE source = ? ORDER BY date DESC LIMIT ?",
                (source, days),
            )
        else:
            cur = conn.execute(
                "SELECT * FROM daily_metrics ORDER BY date DESC LIMIT ?",
                (days,),
            )
        rows = [dict(r) for r in cur.fetchall()]
    rows.reverse()
    return rows


def count_metrics(db_path: Optional[Path] = None) -> int:
    with get_conn(db_path) as conn:
        row = conn.execute("SELECT COUNT(*) AS cnt FROM daily_metrics").fetchone()
        return int(row["cnt"])


def clear_demo_data(db_path: Optional[Path] = None) -> None:
    with get_conn(db_path, sync_gcs=True) as conn:
        conn.execute("DELETE FROM daily_metrics WHERE source = 'demo'")
        conn.execute("DELETE FROM calendar_events WHERE source = 'demo'")


def upsert_calendar_events(events: List[Dict[str, Any]], db_path: Optional[Path] = None) -> int:
    with get_conn(db_path) as conn:
        for ev in events:
            conn.execute(
                """
                INSERT INTO calendar_events (id, date, title, start_time, end_time, category, source)
                VALUES (:id, :date, :title, :start_time, :end_time, :category, :source)
                ON CONFLICT(id) DO UPDATE SET
                    date=excluded.date,
                    title=excluded.title,
                    start_time=excluded.start_time,
                    end_time=excluded.end_time,
                    category=excluded.category,
                    source=excluded.source
                """,
                {
                    "id": ev["id"],
                    "date": ev["date"],
                    "title": ev["title"],
                    "start_time": ev["start_time"],
                    "end_time": ev["end_time"],
                    "category": ev.get("category", "general"),
                    "source": ev.get("source", "demo"),
                },
            )
    return len(events)


def get_calendar_events(
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    db_path: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    with get_conn(db_path) as conn:
        if start_date and end_date:
            cur = conn.execute(
                "SELECT * FROM calendar_events WHERE date >= ? AND date <= ? ORDER BY date ASC, start_time ASC",
                (start_date, end_date),
            )
        else:
            cur = conn.execute(
                "SELECT * FROM calendar_events ORDER BY date ASC, start_time ASC"
            )
        return [dict(r) for r in cur.fetchall()]


def list_experiments(db_path: Optional[Path] = None) -> List[Dict[str, Any]]:
    with get_conn(db_path) as conn:
        cur = conn.execute("SELECT * FROM experiments ORDER BY created_at DESC")
        return [dict(r) for r in cur.fetchall()]


def create_experiment(
    name: str,
    hypothesis: str,
    start_date: str,
    target_metric: str = "sleep_score",
    end_date: Optional[str] = None,
    db_path: Optional[Path] = None,
) -> Dict[str, Any]:
    now = _utc_now()
    with get_conn(db_path, sync_gcs=True) as conn:
        cur = conn.execute(
            """
            INSERT INTO experiments (name, hypothesis, start_date, end_date, status, target_metric, created_at)
            VALUES (?, ?, ?, ?, 'active', ?, ?)
            """,
            (name, hypothesis, start_date, end_date, target_metric, now),
        )
        row = conn.execute("SELECT * FROM experiments WHERE id = ?", (cur.lastrowid,)).fetchone()
        return dict(row)


def update_experiment_status(exp_id: int, status: str, end_date: Optional[str] = None, db_path: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    with get_conn(db_path, sync_gcs=True) as conn:
        if end_date:
            conn.execute(
                "UPDATE experiments SET status = ?, end_date = ? WHERE id = ?",
                (status, end_date, exp_id),
            )
        else:
            conn.execute("UPDATE experiments SET status = ? WHERE id = ?", (status, exp_id))
        row = conn.execute("SELECT * FROM experiments WHERE id = ?", (exp_id,)).fetchone()
        return dict(row) if row else None


def save_briefing(date: str, kind: str, model: str, content: str, db_path: Optional[Path] = None) -> Dict[str, Any]:
    now = _utc_now()
    with get_conn(db_path, sync_gcs=True) as conn:
        cur = conn.execute(
            "INSERT INTO briefings (date, kind, model, content, created_at) VALUES (?, ?, ?, ?, ?)",
            (date, kind, model, content, now),
        )
        row = conn.execute("SELECT * FROM briefings WHERE id = ?", (cur.lastrowid,)).fetchone()
        return dict(row)


def get_recent_briefings(limit: int = 10, db_path: Optional[Path] = None) -> List[Dict[str, Any]]:
    with get_conn(db_path) as conn:
        cur = conn.execute("SELECT * FROM briefings ORDER BY created_at DESC LIMIT ?", (limit,))
        return [dict(r) for r in cur.fetchall()]


def save_chat_message(role: str, content: str, interaction_id: Optional[str] = None, db_path: Optional[Path] = None) -> Dict[str, Any]:
    now = _utc_now()
    with get_conn(db_path, sync_gcs=True) as conn:
        cur = conn.execute(
            "INSERT INTO chat_messages (role, content, interaction_id, created_at) VALUES (?, ?, ?, ?)",
            (role, content, interaction_id, now),
        )
        row = conn.execute("SELECT * FROM chat_messages WHERE id = ?", (cur.lastrowid,)).fetchone()
        return dict(row)


def get_chat_history(limit: int = 40, db_path: Optional[Path] = None) -> List[Dict[str, Any]]:
    with get_conn(db_path) as conn:
        cur = conn.execute("SELECT * FROM chat_messages ORDER BY id DESC LIMIT ?", (limit,))
        rows = [dict(r) for r in cur.fetchall()]
    rows.reverse()
    return rows


def clear_chat_history(db_path: Optional[Path] = None) -> None:
    with get_conn(db_path, sync_gcs=True) as conn:
        conn.execute("DELETE FROM chat_messages")


def save_oauth_token(
    provider: str,
    access_token: str,
    refresh_token: Optional[str],
    expires_at: int,
    scope: str,
    health_user_id: Optional[str] = None,
    db_path: Optional[Path] = None,
) -> None:
    now = _utc_now()
    with get_conn(db_path, sync_gcs=True) as conn:
        conn.execute(
            """
            INSERT INTO oauth_tokens (provider, access_token, refresh_token, expires_at, scope, health_user_id, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(provider) DO UPDATE SET
                access_token=excluded.access_token,
                refresh_token=COALESCE(excluded.refresh_token, oauth_tokens.refresh_token),
                expires_at=excluded.expires_at,
                scope=excluded.scope,
                health_user_id=COALESCE(excluded.health_user_id, oauth_tokens.health_user_id),
                updated_at=excluded.updated_at
            """,
            (provider, access_token, refresh_token, expires_at, scope, health_user_id, now),
        )


def get_oauth_token(provider: str = "google", db_path: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    with get_conn(db_path) as conn:
        row = conn.execute("SELECT * FROM oauth_tokens WHERE provider = ?", (provider,)).fetchone()
        return dict(row) if row else None


def delete_oauth_token(provider: str = "google", db_path: Optional[Path] = None) -> None:
    with get_conn(db_path, sync_gcs=True) as conn:
        conn.execute("DELETE FROM oauth_tokens WHERE provider = ?", (provider,))
