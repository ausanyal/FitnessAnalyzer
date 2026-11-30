"""Personal baselines, z-score anomaly detection, calendar correlations, and CSV export."""

import csv
import io
import math
import statistics
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple


METRIC_SPECS = {
    "readiness_score": {"label": "Readiness", "unit": "/100", "higher_is_better": True},
    "sleep_score": {"label": "Sleep Score", "unit": "/100", "higher_is_better": True},
    "sleep_duration_min": {"label": "Sleep Duration", "unit": "min", "higher_is_better": True},
    "resting_hr": {"label": "Resting HR", "unit": "bpm", "higher_is_better": False},
    "hrv_rmssd": {"label": "HRV (RMSSD)", "unit": "ms", "higher_is_better": True},
    "breathing_rate": {"label": "Breathing Rate", "unit": "brpm", "higher_is_better": False},
    "skin_temp_delta": {"label": "Skin Temp Δ", "unit": "°C", "higher_is_better": False},
    "steps": {"label": "Steps", "unit": "steps", "higher_is_better": True},
    "active_zone_min": {"label": "Active Zone Min", "unit": "min", "higher_is_better": True},
}


def hhmm_to_bed_offset(hhmm: Optional[str]) -> Optional[int]:
    """Convert HH:MM to minutes relative to 18:00 so 23:00 -> 300 and 01:00 -> 420."""
    if not hhmm or ":" not in hhmm:
        return None
    try:
        h, m = [int(p) for p in hhmm.split(":")[:2]]
    except ValueError:
        return None
    total = h * 60 + m
    if total < 12 * 60:
        total += 24 * 60
    return total - 18 * 60


def hhmm_to_minutes(hhmm: Optional[str]) -> Optional[int]:
    if not hhmm or ":" not in hhmm:
        return None
    try:
        h, m = [int(p) for p in hhmm.split(":")[:2]]
        return h * 60 + m
    except ValueError:
        return None


def compute_baselines(rows: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Compute personal baselines (mean, std, 7-day avg, latest delta, z-score)."""
    baselines: Dict[str, Dict[str, Any]] = {}
    if not rows:
        return baselines

    latest = rows[-1]
    recent7 = rows[-7:]

    for key, spec in METRIC_SPECS.items():
        vals = [float(r[key]) for r in rows if r.get(key) is not None]
        if not vals:
            continue
        mean_val = statistics.mean(vals)
        std_val = statistics.stdev(vals) if len(vals) >= 2 else 0.0
        r7_vals = [float(r[key]) for r in recent7 if r.get(key) is not None]
        avg_7d = statistics.mean(r7_vals) if r7_vals else mean_val
        latest_val = float(latest[key]) if latest.get(key) is not None else mean_val
        delta = latest_val - mean_val
        z_score = (delta / std_val) if std_val > 1e-6 else 0.0

        # Determine qualitative status
        higher_better = spec["higher_is_better"]
        if key == "skin_temp_delta":
            status = "alert" if latest_val >= 0.45 else ("watch" if latest_val >= 0.3 else "normal")
        elif abs(z_score) < 0.85:
            status = "normal"
        elif (z_score > 0 and higher_better) or (z_score < 0 and not higher_better):
            status = "optimal"
        elif abs(z_score) >= 1.6:
            status = "alert"
        else:
            status = "watch"

        baselines[key] = {
            "label": spec["label"],
            "unit": spec["unit"],
            "mean": round(mean_val, 2),
            "std": round(std_val, 2),
            "range_low": round(mean_val - std_val, 2),
            "range_high": round(mean_val + std_val, 2),
            "avg_7d": round(avg_7d, 2),
            "latest": round(latest_val, 2),
            "delta": round(delta, 2),
            "z_score": round(z_score, 2),
            "status": status,
        }

    # Bedtime consistency baseline
    bed_offsets = [hhmm_to_bed_offset(r.get("bedtime")) for r in rows]
    bed_offsets = [b for b in bed_offsets if b is not None]
    if bed_offsets:
        avg_bed = int(round(statistics.mean(bed_offsets)))
        bed_std = round(statistics.stdev(bed_offsets), 1) if len(bed_offsets) >= 2 else 0.0
        total_min = (18 * 60 + avg_bed) % (24 * 60)
        baselines["bedtime"] = {
            "label": "Avg Bedtime",
            "unit": "local",
            "mean_hhmm": f"{total_min // 60:02d}:{total_min % 60:02d}",
            "std_min": bed_std,
            "latest": latest.get("bedtime"),
            "status": "normal" if bed_std <= 35 else "watch",
        }

    return baselines


def detect_anomalies(
    rows: List[Dict[str, Any]],
    baselines: Dict[str, Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Detect physiological strain, travel/sleep-shift patterns, and notable deviations."""
    anomalies: List[Dict[str, Any]] = []
    if len(rows) < 5:
        return anomalies

    rhr_b = baselines.get("resting_hr")
    hrv_b = baselines.get("hrv_rmssd")
    br_b = baselines.get("breathing_rate")
    bed_offsets = [hhmm_to_bed_offset(r.get("bedtime")) for r in rows]
    valid_beds = [b for b in bed_offsets if b is not None]
    bed_mean = statistics.mean(valid_beds) if valid_beds else 310

    for r in reversed(rows[-14:]):
        d = r["date"]
        rhr = r.get("resting_hr")
        hrv = r.get("hrv_rmssd")
        temp = r.get("skin_temp_delta")
        br = r.get("breathing_rate")
        awakenings = r.get("sleep_awakenings") or 0
        bed_off = hhmm_to_bed_offset(r.get("bedtime"))

        # 1. Illness / physiological strain signature
        strain_signals = []
        if rhr is not None and rhr_b and rhr >= rhr_b["mean"] + max(3.5, 1.4 * rhr_b["std"]):
            strain_signals.append(f"RHR +{rhr - rhr_b['mean']:.1f} bpm")
        if hrv is not None and hrv_b and hrv <= hrv_b["mean"] - max(10.0, 1.4 * hrv_b["std"]):
            strain_signals.append(f"HRV {hrv - hrv_b['mean']:.0f} ms")
        if temp is not None and temp >= 0.4:
            strain_signals.append(f"Skin temp +{temp:.2f}°C")
        if br is not None and br_b and br >= br_b["mean"] + max(1.0, 1.4 * br_b["std"]):
            strain_signals.append(f"Breathing +{br - br_b['mean']:.1f} brpm")

        if len(strain_signals) >= 2:
            anomalies.append(
                {
                    "date": d,
                    "severity": "high" if len(strain_signals) >= 3 else "medium",
                    "type": "physiological_strain",
                    "title": "Elevated Physiological Strain / Possible Early Illness",
                    "detail": "Multiple recovery markers deviated from baseline: " + ", ".join(strain_signals) + ".",
                }
            )

        # 2. Travel / abrupt circadian bedtime shift
        if bed_off is not None and abs(bed_off - bed_mean) >= 75:
            shift_hrs = (bed_off - bed_mean) / 60.0
            direction = "later" if shift_hrs > 0 else "earlier"
            extra = f" with {awakenings} sleep awakenings" if awakenings >= 4 else ""
            anomalies.append(
                {
                    "date": d,
                    "severity": "medium",
                    "type": "circadian_shift",
                    "title": f"Sleep Schedule Shift ({abs(shift_hrs):.1f}h {direction} than usual)",
                    "detail": f"Bedtime was {r.get('bedtime')} vs personal average{extra}. Watch for 2–3 days of circadian recovery.",
                }
            )

    # Deduplicate / cap to most relevant 8 alerts
    return anomalies[:8]


def analyze_calendar_correlations(
    rows: List[Dict[str, Any]],
    events: List[Dict[str, Any]],
    target_bedtime: str = "23:00",
) -> Dict[str, Any]:
    """Cross-reference Google Calendar schedule against Pixel Watch sleep & activity logs."""
    by_date = {r["date"]: r for r in rows}
    events_by_date: Dict[str, List[Dict[str, Any]]] = {}
    for ev in events:
        events_by_date.setdefault(ev["date"], []).append(ev)

    missed_workouts: List[Dict[str, Any]] = []
    late_evening_impacts: List[Dict[str, Any]] = []
    early_morning_pressures: List[Dict[str, Any]] = []

    target_bed_off = hhmm_to_bed_offset(target_bedtime) or 300

    for d, day_events in sorted(events_by_date.items()):
        m = by_date.get(d)
        if not m:
            continue

        for ev in day_events:
            cat = ev.get("category", "general")
            start_min = hhmm_to_minutes(ev.get("start_time"))
            end_min = hhmm_to_minutes(ev.get("end_time"))

            # Scheduled workout vs actual Active Zone Minutes
            if cat == "workout" or any(k in ev["title"].lower() for k in ("run", "gym", "workout", "yoga", "swim", "strength")):
                azm = m.get("active_zone_min") or 0
                if azm < 18:
                    missed_workouts.append(
                        {
                            "date": d,
                            "event": ev["title"],
                            "scheduled_time": ev["start_time"],
                            "active_zone_min": azm,
                        }
                    )

            # Late evening sessions (ending after 21:30) pushing bedtime later
            if cat == "late_work" or (end_min is not None and end_min >= 21 * 60 + 30):
                bed_off = hhmm_to_bed_offset(m.get("bedtime"))
                if bed_off is not None and bed_off > target_bed_off + 20:
                    late_evening_impacts.append(
                        {
                            "date": d,
                            "event": ev["title"],
                            "ended_at": ev["end_time"],
                            "bedtime": m.get("bedtime"),
                            "sleep_score": m.get("sleep_score"),
                        }
                    )

            # Early meetings/classes (before 09:00) vs wake time
            if start_min is not None and start_min <= 9 * 60 and cat != "workout":
                wake_min = hhmm_to_minutes(m.get("wake_time"))
                if wake_min is not None and wake_min >= start_min - 35:
                    early_morning_pressures.append(
                        {
                            "date": d,
                            "event": ev["title"],
                            "event_start": ev["start_time"],
                            "wake_time": m.get("wake_time"),
                            "sleep_duration_min": m.get("sleep_duration_min"),
                        }
                    )

    # Upcoming tomorrow schedule
    today_iso = rows[-1]["date"] if rows else date.today().isoformat()
    tomorrow_iso = (date.fromisoformat(today_iso) + timedelta(days=1)).isoformat()
    tomorrow_events = events_by_date.get(tomorrow_iso, [])

    return {
        "missed_workouts": missed_workouts[-5:],
        "late_evening_impacts": late_evening_impacts[-5:],
        "early_morning_pressures": early_morning_pressures[-5:],
        "tomorrow_date": tomorrow_iso,
        "tomorrow_events": tomorrow_events,
    }


def evaluate_experiments(
    rows: List[Dict[str, Any]],
    experiments: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Compare target metric before vs during each personal habit experiment."""
    results = []
    for exp in experiments:
        metric = exp.get("target_metric", "sleep_score")
        start = exp["start_date"]
        end = exp.get("end_date")
        before = [
            float(r[metric])
            for r in rows
            if r["date"] < start and r.get(metric) is not None
        ]
        during = [
            float(r[metric])
            for r in rows
            if r["date"] >= start and (not end or r["date"] <= end) and r.get(metric) is not None
        ]
        before_avg = round(statistics.mean(before), 2) if before else None
        during_avg = round(statistics.mean(during), 2) if during else None
        delta = round(during_avg - before_avg, 2) if (before_avg is not None and during_avg is not None) else None

        enriched = dict(exp)
        enriched.update(
            {
                "before_avg": before_avg,
                "during_avg": during_avg,
                "delta": delta,
                "days_tracked": len(during),
            }
        )
        results.append(enriched)
    return results


def export_metrics_csv(rows: List[Dict[str, Any]]) -> str:
    """Export daily metrics to CSV string (matches the Fitbit Air article's CSV workflow)."""
    fields = [
        "date",
        "source",
        "readiness_score",
        "sleep_score",
        "sleep_duration_min",
        "deep_sleep_min",
        "rem_sleep_min",
        "light_sleep_min",
        "awake_min",
        "bedtime",
        "wake_time",
        "sleep_awakenings",
        "resting_hr",
        "hrv_rmssd",
        "breathing_rate",
        "skin_temp_delta",
        "steps",
        "active_zone_min",
        "calories",
        "notes",
    ]
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    for r in rows:
        writer.writerow(r)
    return buf.getvalue()
