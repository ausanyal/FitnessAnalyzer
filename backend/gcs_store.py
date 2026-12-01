"""Lightweight Cloud Storage persistence for SQLite DB & settings on Cloud Run.

Uses the Cloud Run metadata server token and GCS JSON REST API with Python stdlib only.
Inactive when GCS_BUCKET is unset (local dev & unit tests).
"""

import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Optional

METADATA_TOKEN_URL = (
    "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token"
)

_LOCK = threading.Lock()
_TOKEN_CACHE = {"token": None, "expires_at": 0.0}


def get_bucket_name() -> str:
    return os.environ.get("GCS_BUCKET", "").strip()


def _get_access_token() -> Optional[str]:
    now = time.time()
    if _TOKEN_CACHE["token"] and _TOKEN_CACHE["expires_at"] > now + 60:
        return str(_TOKEN_CACHE["token"])

    req = urllib.request.Request(
        METADATA_TOKEN_URL,
        headers={"Metadata-Flavor": "Google"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        token = payload.get("access_token")
        expires_in = int(payload.get("expires_in", 1800))
        if token:
            _TOKEN_CACHE["token"] = token
            _TOKEN_CACHE["expires_at"] = now + expires_in
            return str(token)
    except Exception as exc:
        print(f"[GCS Store] Failed to fetch metadata token: {exc}", flush=True)
    return None


def download_file(object_name: str, local_path: Path) -> bool:
    bucket = get_bucket_name()
    if not bucket:
        return False
    token = _get_access_token()
    if not token:
        return False

    url = (
        f"https://storage.googleapis.com/storage/v1/b/{urllib.parse.quote(bucket, safe='')}"
        f"/o/{urllib.parse.quote(object_name, safe='')}?alt=media"
    )
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"}, method="GET")
    with _LOCK:
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = resp.read()
            local_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = local_path.with_suffix(local_path.suffix + ".tmp")
            tmp_path.write_bytes(data)
            tmp_path.replace(local_path)
            print(f"[GCS Store] Restored gs://{bucket}/{object_name} ({len(data)} bytes)", flush=True)
            return True
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                print(f"[GCS Store] No existing object at gs://{bucket}/{object_name} (fresh start)", flush=True)
                return False
            print(f"[GCS Store] Download error ({exc.code}) for {object_name}: {exc}", flush=True)
            return False
        except Exception as exc:
            print(f"[GCS Store] Download error for {object_name}: {exc}", flush=True)
            return False


def upload_file(object_name: str, local_path: Path, content_type: str = "application/octet-stream") -> bool:
    bucket = get_bucket_name()
    if not bucket or not local_path.exists():
        return False
    token = _get_access_token()
    if not token:
        return False

    url = (
        f"https://storage.googleapis.com/upload/storage/v1/b/{urllib.parse.quote(bucket, safe='')}"
        f"/o?uploadType=media&name={urllib.parse.quote(object_name, safe='')}"
    )
    with _LOCK:
        try:
            data = local_path.read_bytes()
            req = urllib.request.Request(
                url,
                data=data,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": content_type,
                    "Content-Length": str(len(data)),
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                resp.read()
            return True
        except Exception as exc:
            print(f"[GCS Store] Upload error for {object_name}: {exc}", flush=True)
            return False
