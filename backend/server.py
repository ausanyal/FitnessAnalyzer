"""Local threaded HTTP server for HealthTracker REST API, Google OAuth, and static frontend."""

import json
import mimetypes
import urllib.parse
from datetime import date
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional

from backend.analytics import (
    analyze_calendar_correlations,
    compute_baselines,
    compute_derivatives,
    detect_anomalies,
    evaluate_experiments,
    export_ai_dossier,
    export_metrics_csv,
)
from backend.config import FRONTEND_DIR, get_config, get_public_config, save_settings
from backend.database import (
    clear_chat_history,
    create_experiment,
    get_calendar_events,
    get_chat_history,
    get_daily_metrics,
    get_recent_briefings,
    init_db,
    list_experiments,
    save_briefing,
    save_chat_message,
    update_experiment_status,
)
from backend.demo_data import seed_demo_data_if_empty
from backend.gemini_coach import (
    chat_with_coach,
    generate_briefing,
    poll_deep_research,
    start_deep_research,
)
from backend.google_oauth import (
    build_auth_url,
    disconnect_google,
    exchange_code_for_tokens,
    get_connection_status,
    sync_google_health_and_calendar,
)


def build_dashboard_payload(days: int = 30, request_origin: str = "") -> Dict[str, Any]:
    cfg = get_config(request_origin=request_origin)
    rows = get_daily_metrics(days=days)
    start_d = rows[0]["date"] if rows else None
    end_d = None
    if rows:
        # Include tomorrow for upcoming schedule briefing
        end_d = date.fromisoformat(rows[-1]["date"]).toordinal() + 2
        end_d = date.fromordinal(end_d).isoformat()
    events = get_calendar_events(start_date=start_d, end_date=end_d) if start_d else []
    baselines = compute_baselines(rows)
    derivatives = compute_derivatives(rows, baselines, target_sleep_hours=cfg["target_sleep_hours"])
    anomalies = detect_anomalies(rows, baselines)
    correlations = analyze_calendar_correlations(rows, events, target_bedtime=cfg["target_bedtime"])
    experiments = evaluate_experiments(rows, list_experiments())
    briefings = get_recent_briefings(limit=6)

    return {
        "metrics": rows,
        "baselines": baselines,
        "derivatives": derivatives,
        "anomalies": anomalies,
        "calendar_events": events,
        "correlations": correlations,
        "experiments": experiments,
        "briefings": briefings,
        "connection": get_connection_status(),
        "config": get_public_config(request_origin=request_origin),
    }


class HealthTrackerHandler(BaseHTTPRequestHandler):
    server_version = "HealthTracker/1.0"

    def _request_origin(self) -> str:
        host = self.headers.get("X-Forwarded-Host") or self.headers.get("Host")
        if not host:
            return ""
        proto = self.headers.get("X-Forwarded-Proto") or ("https" if host.endswith(".run.app") else "http")
        return f"{proto}://{host}"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        # Quiet clean request log
        print(f"[HealthTracker] {self.address_string()} - {format % args}")

    def _send_json(self, payload: Any, status: int = HTTPStatus.OK) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _send_text(self, text: str, content_type: str = "text/plain; charset=utf-8", status: int = HTTPStatus.OK, extra_headers: Optional[Dict[str, str]] = None) -> None:
        raw = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(raw)))
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def _read_json_body(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        raw = self.rfile.read(length).decode("utf-8")
        return json.loads(raw) if raw else {}

    def _serve_static(self, rel_path: str) -> None:
        clean = rel_path.lstrip("/") or "index.html"
        target = (FRONTEND_DIR / clean).resolve()
        if not str(target).startswith(str(FRONTEND_DIR.resolve())) or not target.is_file():
            self._send_text("Not Found", status=HTTPStatus.NOT_FOUND)
            return
        mime, _ = mimetypes.guess_type(str(target))
        data = target.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", f"{mime or 'application/octet-stream'}; charset=utf-8" if (mime or "").startswith("text/") or mime == "application/javascript" else (mime or "application/octet-stream"))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        try:
            origin = self._request_origin()

            if path == "/healthz":
                self._send_json({"status": "ok"})
                return

            if path == "/api/dashboard":
                days = int((qs.get("days") or ["30"])[0])
                days = max(7, min(90, days))
                self._send_json(build_dashboard_payload(days=days, request_origin=origin))
                return

            if path == "/api/settings":
                self._send_json({"config": get_public_config(request_origin=origin), "connection": get_connection_status()})
                return

            if path == "/api/chat":
                self._send_json({"messages": get_chat_history()})
                return

            if path == "/api/export/csv":
                days = int((qs.get("days") or ["90"])[0])
                rows = get_daily_metrics(days=days)
                csv_text = export_metrics_csv(rows)
                self._send_text(
                    csv_text,
                    content_type="text/csv; charset=utf-8",
                    extra_headers={"Content-Disposition": 'attachment; filename="pixel-watch-health-export.csv"'},
                )
                return

            if path == "/api/export/dossier":
                days = int((qs.get("days") or ["90"])[0])
                payload = build_dashboard_payload(days=days, request_origin=origin)
                md = export_ai_dossier(
                    rows=payload["metrics"],
                    baselines=payload["baselines"],
                    derivatives=payload["derivatives"],
                    anomalies=payload["anomalies"],
                    experiments=payload["experiments"],
                )
                self._send_text(
                    md,
                    content_type="text/markdown; charset=utf-8",
                    extra_headers={"Content-Disposition": 'attachment; filename="pixel-watch-ai-dossier.md"'},
                )
                return

            if path == "/api/deep-research":
                inter_id = (qs.get("id") or [""])[0]
                if not inter_id:
                    self._send_json({"error": "Missing id"}, status=HTTPStatus.BAD_REQUEST)
                    return
                self._send_json(poll_deep_research(inter_id))
                return

            if path == "/auth/google/start":
                provider = (qs.get("provider") or ["google_health"])[0]
                url, err = build_auth_url(provider=provider, request_origin=origin)
                if err or not url:
                    self._send_json({"error": err}, status=HTTPStatus.BAD_REQUEST)
                    return
                self._send_json({"auth_url": url})
                return

            if path == "/auth/google/callback":
                error = (qs.get("error") or [None])[0]
                if error:
                    self._send_text(
                        f"<h2>Google Sign-In Cancelled</h2><p>{error}</p><p><a href='/'>Return to HealthTracker</a></p>",
                        content_type="text/html; charset=utf-8",
                        status=HTTPStatus.BAD_REQUEST,
                    )
                    return
                code = (qs.get("code") or [""])[0]
                state = (qs.get("state") or [""])[0]
                exchange_code_for_tokens(code, state, request_origin=origin)
                # Redirect back to dashboard with connected flag
                self.send_response(HTTPStatus.FOUND)
                self.send_header("Location", "/?oauth=connected")
                self.end_headers()
                return

            # Static frontend files
            if path == "/" or not path.startswith("/api/"):
                self._serve_static(path if path != "/" else "index.html")
                return

            self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)
        except Exception as exc:
            self._send_json({"error": str(exc)}, status=HTTPStatus.INTERNAL_SERVER_ERROR)

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        try:
            body = self._read_json_body()

            if path == "/api/settings":
                save_settings(body)
                self._send_json({"config": get_public_config(), "connection": get_connection_status()})
                return

            if path == "/api/sync":
                days = int(body.get("days", 30))
                result = sync_google_health_and_calendar(days=days)
                self._send_json({"sync": result, "dashboard": build_dashboard_payload(days=days)})
                return

            if path == "/api/demo/reset":
                seed_demo_data_if_empty(force=True)
                self._send_json({"ok": True, "dashboard": build_dashboard_payload(days=30)})
                return

            if path == "/auth/google/disconnect":
                disconnect_google()
                self._send_json({"ok": True, "connection": get_connection_status()})
                return

            if path == "/api/briefing":
                kind = body.get("kind", "morning")
                if kind not in ("morning", "evening"):
                    kind = "morning"
                model_override = body.get("model")
                payload = build_dashboard_payload(days=30)
                content, model_used = generate_briefing(
                    kind=kind,
                    rows=payload["metrics"],
                    baselines=payload["baselines"],
                    anomalies=payload["anomalies"],
                    correlations=payload["correlations"],
                    experiments=payload["experiments"],
                    derivatives=payload["derivatives"],
                    model_override=model_override,
                )
                latest_date = payload["metrics"][-1]["date"] if payload["metrics"] else date.today().isoformat()
                saved = save_briefing(date=latest_date, kind=kind, model=model_used, content=content)
                self._send_json({"briefing": saved})
                return

            if path == "/api/deep-research":
                topic = (body.get("topic") or "Design a 4-week evidence-based sleep, HRV, and training recovery protocol for my Pixel Watch baselines.").strip()
                payload = build_dashboard_payload(days=60)
                result = start_deep_research(
                    topic=topic,
                    rows=payload["metrics"],
                    baselines=payload["baselines"],
                    anomalies=payload["anomalies"],
                    experiments=payload["experiments"],
                    derivatives=payload["derivatives"],
                )
                self._send_json(result)
                return

            if path == "/api/chat":
                message = (body.get("message") or "").strip()
                if not message:
                    self._send_json({"error": "Message cannot be empty"}, status=HTTPStatus.BAD_REQUEST)
                    return

                model_override = body.get("model")
                history = get_chat_history(limit=10)
                prev_id = None
                for h in reversed(history):
                    if h.get("interaction_id"):
                        prev_id = h["interaction_id"]
                        break

                save_chat_message("user", message)
                payload = build_dashboard_payload(days=30)
                reply, interaction_id, model_used = chat_with_coach(
                    user_message=message,
                    rows=payload["metrics"],
                    baselines=payload["baselines"],
                    anomalies=payload["anomalies"],
                    correlations=payload["correlations"],
                    experiments=payload["experiments"],
                    previous_interaction_id=prev_id,
                    derivatives=payload["derivatives"],
                    model_override=model_override,
                )
                saved = save_chat_message("assistant", reply, interaction_id=interaction_id)
                self._send_json({"reply": saved, "model": model_used})
                return

            if path == "/api/chat/clear":
                clear_chat_history()
                self._send_json({"ok": True})
                return

            if path == "/api/experiments":
                name = (body.get("name") or "").strip()
                hypothesis = (body.get("hypothesis") or "").strip()
                start_date = (body.get("start_date") or date.today().isoformat()).strip()
                target_metric = (body.get("target_metric") or "sleep_score").strip()
                if not name:
                    self._send_json({"error": "Experiment name is required"}, status=HTTPStatus.BAD_REQUEST)
                    return
                exp = create_experiment(
                    name=name,
                    hypothesis=hypothesis or "Track impact on personal health baseline.",
                    start_date=start_date,
                    target_metric=target_metric,
                )
                self._send_json({"experiment": exp}, status=HTTPStatus.CREATED)
                return

            if path.startswith("/api/experiments/") and path.endswith("/complete"):
                exp_id = int(path.split("/")[3])
                updated = update_experiment_status(exp_id, "completed", end_date=date.today().isoformat())
                self._send_json({"experiment": updated})
                return

            self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)
        except Exception as exc:
            self._send_json({"error": str(exc)}, status=HTTPStatus.INTERNAL_SERVER_ERROR)


def run_server(host: Optional[str] = None, port: Optional[int] = None) -> None:
    init_db()
    seed_demo_data_if_empty()
    cfg = get_config()
    bind_host = host or cfg["host"]
    bind_port = int(port or cfg["port"])

    server = ThreadingHTTPServer((bind_host, bind_port), HealthTrackerHandler)
    print(f"PulseCoach (Pixel Watch Health Tracker) running at http://{bind_host}:{bind_port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down PulseCoach server...")
    finally:
        server.server_close()
