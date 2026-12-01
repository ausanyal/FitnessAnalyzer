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
DEEP_RESEARCH_AGENT = "deep-research-preview-04-2026"
ALLOWED_MODELS = {
    "gemini-4-hydrogen",
    "gemini-4-argon",
    "gemini-4-neon",
    "gemini-4-carbon",
}

SYSTEM_INSTRUCTION = """You are PulseCoach, an analytical, warm, evidence-based personal health and sleep coach powered by Pixel Watch (Google Health) data.
Your coaching style mirrors a thoughtful personal health analyst:
1. Always ground insights in the user's personal baselines (z-scores, 7-day vs 30-day averages) rather than generic population averages.
2. Look for cross-signal patterns: e.g., RHR + Skin Temp + HRV shifts (early illness/strain), bedtime shifts + awakenings (travel/circadian drift), or sleep stage balance.
3. Give concrete, realistic recommendations (bedtime windows, wind-down habits, recovery/workout intensity adjustments) tailored to their recent recovery trends.
4. Format responses in clean Markdown with short scannable sections and bullet points. Never diagnose medical conditions; frame physiological alerts as recovery/wellness signals.
"""


def _build_health_context(
    rows: List[Dict[str, Any]],
    baselines: Dict[str, Dict[str, Any]],
    anomalies: List[Dict[str, Any]],
    correlations: Dict[str, Any],
    experiments: List[Dict[str, Any]],
    derivatives: Optional[Dict[str, Any]] = None,
) -> str:
    recent = rows[-14:] if rows else []
    deriv_summary = {}
    if derivatives:
        deriv_summary = {
            "acwr": derivatives.get("acwr"),
            "autonomic": derivatives.get("autonomic"),
            "sleep_circadian": derivatives.get("sleep_circadian"),
            "illness_radar": derivatives.get("illness_radar"),
            "personal_correlations": derivatives.get("personal_correlations"),
        }
    payload = {
        "latest_day": rows[-1] if rows else None,
        "advanced_derivatives": deriv_summary,
        "baselines_30d": baselines,
        "recent_14_days": [
            {
                "date": r["date"],
                "readiness": r.get("readiness_score"),
                "sleep_score": r.get("sleep_score"),
                "sleep_min": r.get("sleep_duration_min"),
                "deep_min": r.get("deep_sleep_min"),
                "rem_min": r.get("rem_sleep_min"),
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


def _resolve_model(model_override: Optional[str], default_model: str) -> str:
    if model_override and model_override in ALLOWED_MODELS:
        return model_override
    return default_model if default_model in ALLOWED_MODELS else DEFAULT_MODEL


def generate_briefing(
    kind: str,
    rows: List[Dict[str, Any]],
    baselines: Dict[str, Dict[str, Any]],
    anomalies: List[Dict[str, Any]],
    correlations: Dict[str, Any],
    experiments: List[Dict[str, Any]],
    derivatives: Optional[Dict[str, Any]] = None,
    model_override: Optional[str] = None,
) -> Tuple[str, str]:
    """Generate a Morning or Evening briefing. Returns (markdown_content, model_used)."""
    cfg = get_config()
    api_key = cfg["gemini_api_key"]
    model = _resolve_model(model_override, cfg["gemini_model"] or DEFAULT_MODEL)

    if not api_key:
        return (
            _local_fallback_briefing(kind, rows, baselines, anomalies, correlations, experiments),
            "local-preview",
        )

    context_json = _build_health_context(rows, baselines, anomalies, correlations, experiments, derivatives=derivatives)
    if kind == "evening":
        task = (
            "Write a concise, actionable **Evening Wind-Down Briefing** based on today's activity load (ACWR), "
            "recent sleep architecture (Deep/REM %, Sleep Debt, Circadian Drift), HRV CV%, and any strain anomalies. "
            "Include a specific recommended bedtime window tonight, one recovery focus, and an active experiment check-in."
        )
    else:
        task = (
            "Write a concise, actionable **Morning Health & Readiness Briefing** comparing last night's sleep and vitals "
            "(RHR, HRV, HRV CV%, skin temp, breathing rate, Illness Radar, ACWR) against personal 30-day baselines, "
            "highlighting any anomaly or strain recovery, and suggesting ideal training/recovery intensity today."
        )

    prompt = f"{task}\n\nHere is the user's structured Pixel Watch telemetry & derivatives:\n```json\n{context_json}\n```"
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
    derivatives: Optional[Dict[str, Any]] = None,
    model_override: Optional[str] = None,
) -> Tuple[str, Optional[str], str]:
    """Chat with the AI Health Coach. Returns (reply_markdown, interaction_id, model_used)."""
    cfg = get_config()
    api_key = cfg["gemini_api_key"]
    model = _resolve_model(model_override, cfg["gemini_model"] or DEFAULT_MODEL)

    if not api_key:
        reply = _local_fallback_chat(user_message, rows, baselines, anomalies, correlations)
        return reply, None, "local-preview"

    context_json = _build_health_context(rows, baselines, anomalies, correlations, experiments, derivatives=derivatives)
    prompt = (
        f"User question: {user_message}\n\n"
        f"Current Pixel Watch telemetry & advanced derivatives:\n```json\n{context_json}\n```"
    )
    text, interaction_id = _call_gemini(
        prompt,
        api_key=api_key,
        model=model,
        previous_interaction_id=previous_interaction_id,
    )
    return text, interaction_id, model


def start_deep_research(
    topic: str,
    rows: List[Dict[str, Any]],
    baselines: Dict[str, Dict[str, Any]],
    anomalies: List[Dict[str, Any]],
    experiments: List[Dict[str, Any]],
    derivatives: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Start a Gemini Deep Research background task grounded in the user's Pixel Watch metrics."""
    cfg = get_config()
    api_key = cfg["gemini_api_key"]
    if not api_key:
        return {
            "status": "completed",
            "id": "local-preview",
            "agent": "local-preview",
            "output_text": (
                f"### Deep Research Preview: {topic}\n\n"
                "Add your **Gemini API Key** in **Settings & OAuth** to run live **Gemini Deep Research (`deep-research-preview-04-2026`)**, "
                "which combines peer-reviewed sleep/sports-science literature with your exact Pixel Watch derivatives (ACWR, HRV CV%, Sleep Debt, and Circadian Drift).\n\n"
                "> *Tip: You can also click **AI Dossier** in the top bar to export a ready-to-paste Markdown dossier for your Google AI Pro Gemini app or NotebookLM.*"
            ),
        }

    context_json = _build_health_context(rows, baselines, anomalies, {}, experiments, derivatives=derivatives)
    prompt = (
        f"Conduct an evidence-based Deep Research report tailored to this user's Pixel Watch telemetry and derivatives.\n"
        f"Research question: {topic}\n\n"
        f"Ground every protocol, threshold, and recommendation in peer-reviewed sleep/sports physiology AND the user's actual numbers below:\n"
        f"```json\n{context_json}\n```"
    )

    try:
        from google import genai  # type: ignore

        client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})
        inter = client.interactions.create(
            agent=DEEP_RESEARCH_AGENT,
            input=prompt,
            background=True,
        )
        return {
            "id": getattr(inter, "id", None),
            "status": getattr(inter, "status", "in_progress"),
            "agent": DEEP_RESEARCH_AGENT,
            "output_text": getattr(inter, "output_text", None) or "",
        }
    except ImportError:
        pass

    req = urllib.request.Request(
        INTERACTIONS_REST_URL,
        data=json.dumps({"agent": DEEP_RESEARCH_AGENT, "input": prompt, "background": True}).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
            "Api-Revision": API_REVISION,
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return {
        "id": data.get("id"),
        "status": data.get("status", "in_progress"),
        "agent": DEEP_RESEARCH_AGENT,
        "output_text": data.get("output_text") or "",
    }


def poll_deep_research(interaction_id: str) -> Dict[str, Any]:
    """Poll status of a running Gemini Deep Research background interaction."""
    cfg = get_config()
    api_key = cfg["gemini_api_key"]
    if not api_key or interaction_id == "local-preview":
        return {"id": interaction_id, "status": "completed", "output_text": ""}

    try:
        from google import genai  # type: ignore

        client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})
        inter = client.interactions.get(interaction_id)
        return {
            "id": getattr(inter, "id", interaction_id),
            "status": getattr(inter, "status", "in_progress"),
            "output_text": getattr(inter, "output_text", None) or "",
        }
    except ImportError:
        pass

    req = urllib.request.Request(
        f"{INTERACTIONS_REST_URL}/{interaction_id}",
        headers={
            "x-goog-api-key": api_key,
            "Api-Revision": API_REVISION,
        },
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    text_parts: List[str] = []
    if isinstance(data.get("output_text"), str):
        text_parts.append(data["output_text"])
    else:
        for step in data.get("steps") or []:
            if step.get("type") == "model_output":
                for block in step.get("content") or []:
                    if block.get("type") == "text" and block.get("text"):
                        text_parts.append(block["text"])
    return {
        "id": data.get("id", interaction_id),
        "status": data.get("status", "in_progress"),
        "output_text": "\n".join(text_parts).strip(),
    }
