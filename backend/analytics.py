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


def _pearson_r(xs: List[float], ys: List[float]) -> Optional[float]:
    n = len(xs)
    if n < 5 or n != len(ys):
        return None
    mx = statistics.mean(xs)
    my = statistics.mean(ys)
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    den_x = math.sqrt(sum((x - mx) ** 2 for x in xs))
    den_y = math.sqrt(sum((y - my) ** 2 for y in ys))
    if den_x < 1e-9 or den_y < 1e-9:
        return None
    return round(num / (den_x * den_y), 3)


def compute_derivatives(
    rows: List[Dict[str, Any]],
    baselines: Dict[str, Dict[str, Any]],
    target_sleep_hours: float = 7.5,
) -> Dict[str, Any]:
    """Compute advanced sports-science & circadian derivatives beyond standard Google Health metrics."""
    if not rows:
        return {}

    latest = rows[-1]
    recent7 = rows[-7:]
    recent14 = rows[-14:]
    recent28 = rows[-28:]

    # 1. ACWR (Acute:Chronic Workload Ratio) using Active Zone Min + Steps load
    def _day_load(r: Dict[str, Any]) -> float:
        azm = float(r.get("active_zone_min") or 0)
        steps = float(r.get("steps") or 0)
        return azm * 1.6 + steps / 180.0

    acute_load = statistics.mean([_day_load(r) for r in recent7]) if recent7 else 0.0
    chronic_load = statistics.mean([_day_load(r) for r in recent28]) if recent28 else 0.0
    acwr = round(acute_load / chronic_load, 2) if chronic_load > 1e-6 else 1.0
    if acwr < 0.8:
        acwr_zone, acwr_status = "Detraining / Low Load", "watch"
    elif acwr <= 1.3:
        acwr_zone, acwr_status = "Optimal Sweet Spot", "optimal"
    elif acwr <= 1.5:
        acwr_zone, acwr_status = "High Load / Functional Overreach", "watch"
    else:
        acwr_zone, acwr_status = "Overreaching / Injury Risk", "alert"

    # 2. Autonomic Balance: 7-day HRV CV% + HRV/RHR Ratio
    hrv7 = [float(r["hrv_rmssd"]) for r in recent7 if r.get("hrv_rmssd") is not None]
    hrv_cv = None
    if len(hrv7) >= 2 and statistics.mean(hrv7) > 0:
        hrv_cv = round((statistics.stdev(hrv7) / statistics.mean(hrv7)) * 100.0, 1)
    if hrv_cv is None:
        cv_status, cv_label = "normal", "Insufficient Data"
    elif hrv_cv <= 10.0:
        cv_status, cv_label = "optimal", "Stable Adaptation"
    elif hrv_cv <= 15.0:
        cv_status, cv_label = "watch", "Moderate Variability"
    else:
        cv_status, cv_label = "alert", "Autonomic Stress"

    latest_hrv = latest.get("hrv_rmssd")
    latest_rhr = latest.get("resting_hr")
    hrv_rhr_ratio = round(float(latest_hrv) / float(latest_rhr), 2) if (latest_hrv and latest_rhr) else None

    # 3. Cumulative 14-day Sleep Debt & Circadian Midpoint Drift
    target_min = target_sleep_hours * 60.0
    debt_mins = [
        target_min - float(r["sleep_duration_min"])
        for r in recent14
        if r.get("sleep_duration_min") is not None
    ]
    sleep_debt_hrs = round(max(0.0, sum(debt_mins) / 60.0), 1) if debt_mins else 0.0
    debt_status = "optimal" if sleep_debt_hrs <= 1.5 else ("watch" if sleep_debt_hrs <= 4.0 else "alert")

    midpoints = []
    for r in recent14:
        bed_off = hhmm_to_bed_offset(r.get("bedtime"))
        dur = r.get("sleep_duration_min")
        if bed_off is not None and dur:
            midpoints.append(bed_off + dur / 2.0)
    midpoint_drift_min = round(statistics.stdev(midpoints), 1) if len(midpoints) >= 2 else 0.0
    circadian_score = int(round(max(30, min(100, 100 - midpoint_drift_min * 1.15))))
    circadian_status = "optimal" if circadian_score >= 80 else ("watch" if circadian_score >= 62 else "alert")

    # 4. Sleep Architecture & Efficiency (7-day average)
    eff_vals, deep_pcts, rem_pcts, frag_vals = [], [], [], []
    for r in recent7:
        dur = r.get("sleep_duration_min") or 0
        awake = r.get("awake_min") or 0
        deep = r.get("deep_sleep_min") or 0
        rem = r.get("rem_sleep_min") or 0
        awakenings = r.get("sleep_awakenings") or 0
        if dur > 0:
            eff_vals.append((dur / (dur + awake)) * 100.0)
            if deep > 0:
                deep_pcts.append((deep / dur) * 100.0)
            if rem > 0:
                rem_pcts.append((rem / dur) * 100.0)
            frag_vals.append(awakenings / (dur / 60.0))

    sleep_efficiency = round(statistics.mean(eff_vals), 1) if eff_vals else None
    deep_pct = round(statistics.mean(deep_pcts), 1) if deep_pcts else None
    rem_pct = round(statistics.mean(rem_pcts), 1) if rem_pcts else None
    frag_index = round(statistics.mean(frag_vals), 2) if frag_vals else None

    # 5. Allostatic Load / Early Illness Radar (0-100 composite strain score)
    rhr_z = baselines.get("resting_hr", {}).get("z_score", 0.0)
    hrv_z = baselines.get("hrv_rmssd", {}).get("z_score", 0.0)
    br_z = baselines.get("breathing_rate", {}).get("z_score", 0.0)
    temp_val = float(latest.get("skin_temp_delta") or 0.0)

    strain_raw = (
        max(0.0, rhr_z) * 18.0
        + max(0.0, -hrv_z) * 18.0
        + max(0.0, br_z) * 14.0
        + max(0.0, temp_val / 0.25) * 18.0
    )
    illness_radar_score = int(round(max(0, min(100, strain_raw))))
    if illness_radar_score < 30:
        radar_label, radar_status = "Low Strain · Clear", "optimal"
    elif illness_radar_score < 60:
        radar_label, radar_status = "Moderate Load · Monitor", "watch"
    else:
        radar_label, radar_status = "Elevated Strain · Prioritize Rest", "alert"

    # 6. 6-Axis Biometric Radar (normalized 0-100: Today vs 30-day Baseline)
    def _norm(val: Optional[float], low: float, high: float, invert: bool = False) -> int:
        if val is None:
            return 50
        pct = (val - low) / max(1e-6, high - low)
        if invert:
            pct = 1.0 - pct
        return int(round(max(10, min(100, pct * 100))))

    b_read = baselines.get("readiness_score", {}).get("mean", 75)
    b_sleep = baselines.get("sleep_score", {}).get("mean", 75)
    b_hrv = baselines.get("hrv_rmssd", {}).get("mean", 60)
    b_rhr = baselines.get("resting_hr", {}).get("mean", 60)
    b_steps = baselines.get("steps", {}).get("mean", 8000)

    biometric_radar = [
        {"axis": "Readiness", "today": _norm(latest.get("readiness_score"), 30, 100), "baseline": _norm(b_read, 30, 100)},
        {"axis": "Sleep", "today": _norm(latest.get("sleep_score"), 30, 100), "baseline": _norm(b_sleep, 30, 100)},
        {"axis": "HRV", "today": _norm(latest.get("hrv_rmssd"), 25, 95), "baseline": _norm(b_hrv, 25, 95)},
        {"axis": "Resting HR", "today": _norm(latest.get("resting_hr"), 45, 78, invert=True), "baseline": _norm(b_rhr, 45, 78, invert=True)},
        {"axis": "Activity", "today": _norm(latest.get("steps"), 1500, 13000), "baseline": _norm(b_steps, 1500, 13000)},
        {"axis": "Circadian", "today": circadian_score, "baseline": 80},
    ]

    # 7. Recovery vs. Strain Quadrant points (last 30 days)
    quadrant_points = []
    for r in rows[-30:]:
        rec = r.get("readiness_score") or r.get("sleep_score")
        load = _day_load(r)
        if rec is not None:
            strain_norm = int(round(max(5, min(100, (load / 145.0) * 100))))
            quadrant_points.append(
                {
                    "date": r["date"],
                    "recovery": int(rec),
                    "strain": strain_norm,
                    "steps": r.get("steps") or 0,
                    "azm": r.get("active_zone_min") or 0,
                }
            )

    # 8. Personal Correlation Engine (same-day and next-day lagged pairs)
    corr_pairs = [
        ("Earlier Bedtime → Higher Sleep Score", "bedtime_offset", "sleep_score", False, True),
        ("Sleep Duration → Next-Day Readiness", "sleep_duration_min", "readiness_score", False, False),
        ("Active Zone Min → Deep Sleep", "active_zone_min", "deep_sleep_min", True, False),
        ("Daily Steps → Next-Day HRV", "steps", "hrv_rmssd", True, False),
        ("Sleep Score → HRV (RMSSD)", "sleep_score", "hrv_rmssd", False, False),
        ("Resting HR → HRV (Inverse)", "resting_hr", "hrv_rmssd", False, False),
    ]

    def _get_val(r: Dict[str, Any], k: str) -> Optional[float]:
        if k == "bedtime_offset":
            off = hhmm_to_bed_offset(r.get("bedtime"))
            return float(off) if off is not None else None
        v = r.get(k)
        return float(v) if v is not None else None

    correlations_list = []
    for label, xk, yk, next_day, invert_x in corr_pairs:
        xs, ys = [], []
        limit = len(rows) - 1 if next_day else len(rows)
        for idx in range(limit):
            xv = _get_val(rows[idx], xk)
            yv = _get_val(rows[idx + 1] if next_day else rows[idx], yk)
            if xv is not None and yv is not None:
                xs.append(-xv if invert_x else xv)
                ys.append(yv)
        r_val = _pearson_r(xs, ys)
        if r_val is not None:
            strength = "Strong" if abs(r_val) >= 0.55 else ("Moderate" if abs(r_val) >= 0.3 else "Weak")
            correlations_list.append(
                {
                    "label": label,
                    "x_key": xk,
                    "y_key": yk,
                    "next_day": next_day,
                    "r": r_val,
                    "strength": strength,
                    "n": len(xs),
                }
            )
    correlations_list.sort(key=lambda item: abs(item["r"]), reverse=True)

    return {
        "acwr": {
            "ratio": acwr,
            "acute_load": round(acute_load, 1),
            "chronic_load": round(chronic_load, 1),
            "zone": acwr_zone,
            "status": acwr_status,
        },
        "autonomic": {
            "hrv_cv_pct": hrv_cv,
            "cv_label": cv_label,
            "cv_status": cv_status,
            "hrv_rhr_ratio": hrv_rhr_ratio,
        },
        "sleep_circadian": {
            "sleep_debt_14d_hrs": sleep_debt_hrs,
            "debt_status": debt_status,
            "midpoint_drift_min": midpoint_drift_min,
            "circadian_score": circadian_score,
            "circadian_status": circadian_status,
            "sleep_efficiency_pct": sleep_efficiency,
            "deep_pct": deep_pct,
            "rem_pct": rem_pct,
            "fragmentation_index": frag_index,
        },
        "illness_radar": {
            "score": illness_radar_score,
            "label": radar_label,
            "status": radar_status,
        },
        "biometric_radar": biometric_radar,
        "quadrant_points": quadrant_points,
        "personal_correlations": correlations_list,
    }


def export_ai_dossier(
    rows: List[Dict[str, Any]],
    baselines: Dict[str, Dict[str, Any]],
    derivatives: Dict[str, Any],
    anomalies: List[Dict[str, Any]],
    experiments: List[Dict[str, Any]],
) -> str:
    """Generate a rich Markdown health dossier ready to paste into Google AI Pro / NotebookLM."""
    lines = [
        "# Pixel Watch Personal Health Dossier (PulseCoach Export)",
        f"**Window**: {rows[0]['date']} to {rows[-1]['date']} ({len(rows)} days)" if rows else "**Window**: No data",
        "",
        "## 1. Advanced Physiological Derivatives",
    ]
    acwr = derivatives.get("acwr") or {}
    auto = derivatives.get("autonomic") or {}
    sc = derivatives.get("sleep_circadian") or {}
    radar = derivatives.get("illness_radar") or {}
    lines.extend(
        [
            f"- **Training Load (ACWR)**: `{acwr.get('ratio', '—')}` ({acwr.get('zone', '—')}; acute {acwr.get('acute_load', '—')} vs chronic {acwr.get('chronic_load', '—')})",
            f"- **Autonomic Stability (7d HRV CV%)**: `{auto.get('hrv_cv_pct', '—')}%` ({auto.get('cv_label', '—')}) · **HRV/RHR Ratio**: `{auto.get('hrv_rhr_ratio', '—')}`",
            f"- **14-Day Cumulative Sleep Debt**: `{sc.get('sleep_debt_14d_hrs', '—')} hrs` · **Circadian Consistency**: `{sc.get('circadian_score', '—')}/100` (±{sc.get('midpoint_drift_min', '—')} min midpoint drift)",
            f"- **Sleep Architecture (7d avg)**: Efficiency `{sc.get('sleep_efficiency_pct', '—')}%` · Deep `{sc.get('deep_pct', '—')}%` · REM `{sc.get('rem_pct', '—')}%` · Fragmentation `{sc.get('fragmentation_index', '—')}/hr`",
            f"- **Allostatic Load / Illness Radar**: `{radar.get('score', '—')}/100` ({radar.get('label', '—')})",
            "",
            "## 2. Personal 30-Day Baselines",
        ]
    )
    for k, b in baselines.items():
        if "mean" in b:
            lines.append(
                f"- **{b['label']}**: Latest `{b['latest']} {b['unit']}` | 30d avg `{b['mean']}` (normal `{b['range_low']}–{b['range_high']}`) | 7d avg `{b['avg_7d']}` | z=`{b['z_score']}`"
            )

    if derivatives.get("personal_correlations"):
        lines.extend(["", "## 3. Statistically Computed Personal Correlations"])
        for c in derivatives["personal_correlations"]:
            lines.append(f"- **{c['label']}**: `r = {c['r']:+.3f}` ({c['strength']}, n={c['n']})")

    if anomalies:
        lines.extend(["", "## 4. Detected Anomalies & Strain Signals"])
        for a in anomalies:
            lines.append(f"- **{a['date']} — {a['title']}**: {a['detail']}")

    if experiments:
        lines.extend(["", "## 5. Habit Experiments"])
        for e in experiments:
            lines.append(
                f"- **{e['name']}** ({e['target_metric']}): Before `{e.get('before_avg')}` → During `{e.get('during_avg')}` (Δ `{e.get('delta')}`, {e.get('days_tracked')} days)"
            )

    lines.extend(
        [
            "",
            "## 6. Daily Telemetry Table (Last 30 Days)",
            "| Date | Readiness | Sleep Score | Sleep (min) | Bed→Wake | HRV (ms) | RHR (bpm) | Temp Δ (°C) | Steps | AZM |",
            "|---|---:|---:|---:|---|---:|---:|---:|---:|---:|",
        ]
    )
    for r in rows[-30:]:
        lines.append(
            f"| {r['date']} | {r.get('readiness_score') or '—'} | {r.get('sleep_score') or '—'} | "
            f"{r.get('sleep_duration_min') or '—'} | {r.get('bedtime') or '—'}→{r.get('wake_time') or '—'} | "
            f"{r.get('hrv_rmssd') or '—'} | {r.get('resting_hr') or '—'} | {r.get('skin_temp_delta') if r.get('skin_temp_delta') is not None else '—'} | "
            f"{r.get('steps') or '—'} | {r.get('active_zone_min') or '—'} |"
        )
    return "\n".join(lines) + "\n"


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
