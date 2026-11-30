"""Gemini AI Health Coach using Gemini 4 Hydrogen (Interactions API).

Primary: official `google-genai` SDK (`client.interactions.create(...)`) when installed.
Fallback 1: Direct HTTPS call to `POST https://generativelanguage.googleapis.com/v1beta/interactions`
            (with `Api-Revision: 2026-05-20` and `x-goog-api-key`) so zero pip installs are required.
Fallback 2: Deterministic local coaching engine when no GEMINI_API_KEY is configured yet.
"""

import json
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

from backend.config import DEFAULT_MODEL, get_config

INTERACTIONS_REST_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
API_REVISION = "2026-05-20"

SYSTEM_INSTRUCTION = """You are PulseCoach, an analytical, warm, evidence-based personal health and sleep coach powered by Pixel Watch (Google Health) and Google Calendar data.
Your coaching style mirrors a thoughtful personal health analyst:
1. Always ground insights in the user's personal baselines (z-scores, 7-day vs 30-day averages) rather than generic population averages.
2. Look for cross-signal patterns: e.g., RHR + Skin Temp + HRV shifts (early illness/strain), bedtime shifts + awakenings (travel/circadian drift), late calendar events pushing bedtime later, or scheduled workouts missing from Active Zone Minutes.
3. Give concrete, realistic, schedule-aware recommendations (specific bedtime windows, wind-down times, recovery intensity adjustments) tailored to tomorrow's calendar.
4. Format responses in clean Markdown with short scannable sections and bullet points. Never diagnose medical conditions; frame physiological alerts as recovery/wellness signals.
"""


def _build_health_context(
    rows: List[Dict[str, Any]],
    baselines: Dict[str, Dict[str, Any]],
    anomalies: List[Dict[str, Any]],
    correlations: Dict[str, Any],
    experiments: List[Dict[str, Any]],
) -> str:
    recent = rows[-10:] if rows else []
    payload = {
        "latest_day": rows[-1] if rows else None,
        "baselines_30d": baselines,
        "recent_10_days": [
            {
                "date": r["date"],
                "readiness": r.get("readiness_score"),
                "sleep_score": r.get("sleep_score"),
                "sleep_min": r.get("sleep_duration_min"),
                "bedtime": r.get("bedtime"),
                "wake": r.get("wake_time"),
                "awakenings": r.get("sleep_awakenings"),
                "rhr": r.get("resting_hr"),
                "hrv": r.get("hrv_rmssd"),
                "br": r.get("breathing_rate"),
                "skin_temp_delta": r.get("skin_temp_delta"),
                "steps": r.get("steps"),
                "azm": r.get("active_zone_min"),
            }
            for r in recent
        ],
        "detected_anomalies": anomalies[:5],
        "calendar_correlations": correlations,
        "habit_experiments": [
            {
                "name": e["name"],
                "target_metric": e["target_metric"],
                "before_avg": e.get("before_avg"),
                "during_avg": e.get("during_avg"),
                "delta": e.get("delta"),
                "days_tracked": e.get("days_tracked"),
            }
            for e in experiments
        ],
    }
    return json.dumps(payload, indent=2)


def _call_gemini(
    prompt: str,
    api_key: str,
    model: str,
    previous_interaction_id: Optional[str] = None,
) -> Tuple[str, Optional[str]]:
    # 1. Try official google-genai SDK if available
    try:
        from google import genai  # type: ignore

        client = genai.Client(api_key=api_key)
        kwargs: Dict[str, Any] = {
            "model": model,
            "system_instruction": SYSTEM_INSTRUCTION,
            "input": prompt,
        }
        if previous_interaction_id:
            kwargs["previous_interaction_id"] = previous_interaction_id
        interaction = client.interactions.create(**kwargs)
        text = getattr(interaction, "output_text", None) or ""
        return text, getattr(interaction, "id", None)
    except ImportError:
        pass

    # 2. Direct REST call to Gemini Interactions API (zero third-party deps)
    body: Dict[str, Any] = {
        "model": model,
        "system_instruction": SYSTEM_INSTRUCTION,
        "input": prompt,
    }
    if previous_interaction_id:
        body["previous_interaction_id"] = previous_interaction_id

    req = urllib.request.Request(
        INTERACTIONS_REST_URL,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
            "Api-Revision": API_REVISION,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Gemini API error ({exc.code}): {err[:400]}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Network error contacting Gemini API: {exc.reason}") from exc

    # Extract text from Interactions API response steps
    text_parts: List[str] = []
    if isinstance(data.get("output_text"), str):
        text_parts.append(data["output_text"])
    else:
        for step in data.get("steps") or []:
            if step.get("type") == "model_output":
                for block in step.get("content") or []:
                    if block.get("type") == "text" and block.get("text"):
                        text_parts.append(block["text"])
        for out in data.get("outputs") or []:
            if out.get("type") == "text" and out.get("text"):
                text_parts.append(out["text"])

    return ("\n".join(text_parts).strip() or "No text response returned from Gemini."), data.get("id")


def _local_fallback_briefing(
    kind: str,
    rows: List[Dict[str, Any]],
    baselines: Dict[str, Dict[str, Any]],
    anomalies: List[Dict[str, Any]],
    correlations: Dict[str, Any],
    experiments: List[Dict[str, Any]],
) -> str:
    if not rows:
        return "No Pixel Watch data is loaded yet. Sync Google Health or load demo data to generate a briefing."

    latest = rows[-1]
    r_b = baselines.get("readiness_score", {})
    s_b = baselines.get("sleep_score", {})
    h_b = baselines.get("hrv_rmssd", {})
    rhr_b = baselines.get("resting_hr", {})

    sleep_hrs = (latest.get("sleep_duration_min") or 0) / 60.0
    tomorrow_events = correlations.get("tomorrow_events") or []
    first_event = tomorrow_events[0] if tomorrow_events else None

    heading = "Morning Health Briefing" if kind == "morning" else "Evening Wind-Down Briefing"
    lines = [
        f"### {heading} ({latest['date']})",
        "",
        "#### Today vs. Personal Baseline",
        f"- **Readiness**: **{latest.get('readiness_score')}/100** (30-day avg: {r_b.get('mean', '—')})",
        f"- **Sleep**: **{latest.get('sleep_score')}/100** ({sleep_hrs:.1f}h, {latest.get('bedtime')} → {latest.get('wake_time')}; avg {s_b.get('mean', '—')})",
        f"- **HRV**: **{latest.get('hrv_rmssd')} ms** (baseline {h_b.get('mean', '—')} ms) · **RHR**: **{latest.get('resting_hr')} bpm** (baseline {rhr_b.get('mean', '—')} bpm)",
        f"- **Skin Temp Δ**: **{latest.get('skin_temp_delta'):+.2f}°C** · **Breathing**: **{latest.get('breathing_rate')} brpm**",
    ]

    if anomalies:
        lines.append("")
        lines.append("#### Signals to Watch")
        for a in anomalies[:2]:
            lines.append(f"- **{a['date']} — {a['title']}**: {a['detail']}")

    if first_event:
        lines.append("")
        lines.append("#### Schedule-Aware Plan for Tomorrow")
        lines.append(
            f"- First calendar block tomorrow ({correlations.get('tomorrow_date')}): **{first_event['start_time']} — {first_event['title']}**."
        )
        lines.append("- Recommended lights-out window tonight: **22:45–23:05** to protect a full 7.5h sleep cycle before your morning starts.")

    if experiments:
        exp = experiments[0]
        if exp.get("delta") is not None:
            sign = "+" if exp["delta"] >= 0 else ""
            lines.append("")
            lines.append("#### Active Experiment Check-in")
            lines.append(
                f"- **{exp['name']}** ({exp['days_tracked']} days): `{exp['target_metric']}` is **{exp['during_avg']}** vs **{exp['before_avg']}** before (**{sign}{exp['delta']}**)."
            )

    lines.append("")
    lines.append("> *Local preview mode: add your `GEMINI_API_KEY` in Settings to unlock live Gemini 4 Hydrogen coaching.*")
    return "\n".join(lines)


def _local_fallback_chat(
    user_message: str,
    rows: List[Dict[str, Any]],
    baselines: Dict[str, Dict[str, Any]],
    anomalies: List[Dict[str, Any]],
    correlations: Dict[str, Any],
) -> str:
    low = user_message.lower()
    if "hrv" in low or "ill" in low or "sick" in low or "drop" in low:
        hrv_b = baselines.get("hrv_rmssd", {})
        strain = [a for a in anomalies if a["type"] == "physiological_strain"]
        detail = strain[0]["detail"] if strain else "No multi-metric strain cluster in the last 14 days."
        return (
            f"### HRV & Recovery Analysis\n\n"
            f"- Your 30-day HRV baseline is **{hrv_b.get('mean', '—')} ms** (normal range {hrv_b.get('range_low', '—')}–{hrv_b.get('range_high', '—')} ms).\n"
            f"- Latest HRV: **{hrv_b.get('latest', '—')} ms** (7-day avg: {hrv_b.get('avg_7d', '—')} ms).\n"
            f"- **Notable strain signal**: {detail}\n\n"
            f"> *Add your `GEMINI_API_KEY` in Settings for full conversational Gemini 4 Hydrogen analysis.*"
        )
    if "bedtime" in low or "sleep" in low or "calendar" in low or "schedule" in low:
        late = correlations.get("late_evening_impacts") or []
        missed = correlations.get("missed_workouts") or []
        return (
            f"### Calendar & Sleep Correlation\n\n"
            f"- **Late evening blocks affecting bedtime**: {len(late)} detected recently.\n"
            f"- **Scheduled workouts with low Active Zone Min**: {len(missed)} detected recently.\n"
            f"- Aim to wrap screens 45 minutes before your target bedtime ({baselines.get('bedtime', {}).get('mean_hhmm', '23:00')}).\n\n"
            f"> *Add your `GEMINI_API_KEY` in Settings for personalized Gemini 4 Hydrogen coaching.*"
        )
    return (
        f"I reviewed your latest {len(rows)} days of Pixel Watch data (latest Readiness: "
        f"**{rows[-1].get('readiness_score') if rows else '—'}/100**, Sleep: **{rows[-1].get('sleep_score') if rows else '—'}/100**).\n\n"
        f"Add your `GEMINI_API_KEY` in **Settings** to chat live with **Gemini 4 Hydrogen (`gemini-4-hydrogen`)** about any metric, anomaly, or experiment."
    )


def generate_briefing(
    kind: str,
    rows: List[Dict[str, Any]],
    baselines: Dict[str, Dict[str, Any]],
    anomalies: List[Dict[str, Any]],
    correlations: Dict[str, Any],
    experiments: List[Dict[str, Any]],
) -> Tuple[str, str]:
    """Generate a Morning or Evening briefing. Returns (markdown_content, model_used)."""
    cfg = get_config()
    api_key = cfg["gemini_api_key"]
    model = cfg["gemini_model"] or DEFAULT_MODEL

    if not api_key:
        return (
            _local_fallback_briefing(kind, rows, baselines, anomalies, correlations, experiments),
            "local-preview",
        )

    context_json = _build_health_context(rows, baselines, anomalies, correlations, experiments)
    if kind == "evening":
        task = (
            "Write a concise, actionable **Evening Wind-Down Briefing** based on today's activity, recent sleep/HRV trends, "
            "any anomalies, and tomorrow's Google Calendar schedule. Include a specific recommended bedtime window tonight, "
            "one recovery focus, and a brief check-in on any active habit experiment."
        )
    else:
        task = (
            "Write a concise, actionable **Morning Health & Readiness Briefing** comparing last night's sleep and vitals "
            "(RHR, HRV, skin temp, breathing rate) against personal 30-day baselines, highlighting any anomaly or travel/strain recovery, "
            "and suggesting realistic energy/workout pacing around today's and tomorrow's calendar."
        )

    prompt = f"{task}\n\nHere is the user's structured Pixel Watch + Google Calendar telemetry:\n```json\n{context_json}\n```"
    text, _ = _call_gemini(prompt, api_key=api_key, model=model)
    return text, model


def chat_with_coach(
    user_message: str,
    rows: List[Dict[str, Any]],
    baselines: Dict[str, Dict[str, Any]],
    anomalies: List[Dict[str, Any]],
    correlations: Dict[str, Any],
    experiments: List[Dict[str, Any]],
    previous_interaction_id: Optional[str] = None,
) -> Tuple[str, Optional[str], str]:
    """Chat with the AI Health Coach. Returns (reply_markdown, interaction_id, model_used)."""
    cfg = get_config()
    api_key = cfg["gemini_api_key"]
    model = cfg["gemini_model"] or DEFAULT_MODEL

    if not api_key:
        reply = _local_fallback_chat(user_message, rows, baselines, anomalies, correlations)
        return reply, None, "local-preview"

    context_json = _build_health_context(rows, baselines, anomalies, correlations, experiments)
    prompt = (
        f"User question: {user_message}\n\n"
        f"Current Pixel Watch + Google Calendar telemetry:\n```json\n{context_json}\n```"
    )
    text, interaction_id = _call_gemini(
        prompt,
        api_key=api_key,
        model=model,
        previous_interaction_id=previous_interaction_id,
    )
    return text, interaction_id, model
