"""Realistic 30-day Pixel Watch + Google Calendar demo dataset.

Includes subtle, realistic physiological stories inspired by the Fitbit Air AI coaching workflow:
- Personal steady baseline across 30 days
- A 4-day travel / timezone shift window (shifted bedtime + sleep fragmentation + HRV dip)
- A mild 2-day immune strain episode (elevated RHR + skin temp +0.6C + lower HRV) followed by recovery
- Calendar events: early meetings, scheduled morning runs (some missed), late evening deep-work blocks
- An active "No caffeine after 2 PM" experiment over the last 7 days showing measurable sleep improvement
"""

import math
import random
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from backend.database import (
    count_metrics,
    create_experiment,
    list_experiments,
    upsert_calendar_events,
    upsert_daily_metrics,
)


def _minutes_to_hhmm(minutes_from_midnight: int) -> str:
    wrapped = minutes_from_midnight % (24 * 60)
    h = wrapped // 60
    m = wrapped % 60
    return f"{h:02d}:{m:02d}"


def generate_demo_dataset(end_day: Optional[date] = None) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    rng = random.Random(42)
    today = end_day or date.today()
    days = 30
    metrics: List[Dict[str, Any]] = []
    events: List[Dict[str, Any]] = []

    for i in range(days):
        d = today - timedelta(days=(days - 1 - i))
        iso = d.isoformat()
        weekday = d.weekday()  # 0=Mon .. 6=Sun

        # Baseline values for a healthy Pixel Watch wearer
        bed_min = 23 * 60 + 10 + rng.randint(-18, 20)  # ~23:10
        sleep_dur = 445 + rng.randint(-28, 30)  # ~7h 25m
        rhr = 57.5 + rng.uniform(-1.5, 1.5)
        hrv = 64.0 + rng.uniform(-6.5, 7.5)
        br = 14.6 + rng.uniform(-0.5, 0.5)
        skin_temp = rng.uniform(-0.18, 0.18)
        awakenings = rng.randint(1, 3)
        steps = rng.randint(7600, 11800)
        azm = rng.randint(24, 58)
        notes = ""

        # Weekend slightly later bedtime
        if weekday in (4, 5):
            bed_min += 30
            sleep_dur += 20

        # Story 1: Travel / timezone shift (days 11..14)
        if 11 <= i <= 14:
            bed_min += 125  # 2h+ later bedtime shift
            sleep_dur -= 75
            awakenings += 4
            hrv -= 13.5
            rhr += 3.5
            steps += 3200
            notes = "Travel & timezone shift" if i == 11 else "Adjusting to travel schedule"

        # Story 2: Mild immune strain / early illness dip (days 20..21), recovering day 22
        if i in (20, 21):
            rhr += 6.2
            hrv -= 19.0
            skin_temp = 0.62 if i == 20 else 0.48
            br += 1.6
            sleep_dur -= 45
            awakenings += 3
            steps = rng.randint(3100, 4800)
            azm = rng.randint(0, 8)
            notes = "Felt run down / elevated temp"
        elif i == 22:
            rhr += 2.2
            hrv -= 6.0
            skin_temp = 0.22
            notes = "Recovering toward baseline"

        # Story 3: Late evening work blocks on days 17 and 25 pushed bedtime late
        late_work_day = i in (17, 25)
        if late_work_day:
            bed_min += 68
            sleep_dur -= 55
            hrv -= 7.0

        # Story 4: Active habit experiment "No caffeine after 2 PM" (last 7 days: i >= 23)
        if i >= 23 and not late_work_day:
            bed_min -= 16
            sleep_dur += 24
            hrv += 5.5
            awakenings = max(1, awakenings - 1)

        # Compute sleep stages realistically
        sleep_dur = max(270, min(560, int(sleep_dur)))
        deep = int(sleep_dur * rng.uniform(0.16, 0.22))
        rem = int(sleep_dur * rng.uniform(0.20, 0.25))
        awake = max(12, awakenings * rng.randint(6, 11))
        light = max(120, sleep_dur - deep - rem)

        wake_min = bed_min + sleep_dur + awake

        # Sleep score (0-100)
        dur_component = min(45, (sleep_dur / 460.0) * 45)
        stage_component = min(30, ((deep + rem) / max(1, sleep_dur)) * 68)
        restfulness = max(5, 25 - awakenings * 3.2)
        sleep_score = int(round(max(45, min(96, dur_component + stage_component + restfulness))))

        # Readiness score (0-100) driven by HRV, RHR, Sleep Score, Skin Temp
        readiness = (
            0.40 * sleep_score
            + 0.35 * min(100, max(20, (hrv / 72.0) * 85))
            + 0.25 * min(100, max(20, (66.0 - rhr) * 10.5))
            - (14 if skin_temp > 0.4 else 0)
        )
        readiness_score = int(round(max(32, min(97, readiness))))

        # Scheduled workout missed on day 18 and day 26
        if i in (18, 26):
            azm = rng.randint(5, 14)
            steps = rng.randint(4200, 5800)

        metrics.append(
            {
                "date": iso,
                "source": "demo",
                "readiness_score": readiness_score,
                "sleep_score": sleep_score,
                "sleep_duration_min": sleep_dur,
                "deep_sleep_min": deep,
                "rem_sleep_min": rem,
                "light_sleep_min": light,
                "awake_min": awake,
                "bedtime": _minutes_to_hhmm(bed_min),
                "wake_time": _minutes_to_hhmm(wake_min),
                "sleep_awakenings": awakenings,
                "resting_hr": round(rhr, 1),
                "hrv_rmssd": round(hrv, 1),
                "breathing_rate": round(br, 1),
                "skin_temp_delta": round(skin_temp, 2),
                "steps": int(steps),
                "active_zone_min": int(azm),
                "calories": int(1850 + steps * 0.045 + azm * 6.5),
                "notes": notes,
            }
        )

        # Build Google Calendar events for the same day
        if weekday < 5:
            # Morning workout scheduled Mon/Wed/Fri
            if weekday in (0, 2, 4):
                events.append(
                    {
                        "id": f"demo-{iso}-workout",
                        "date": iso,
                        "title": "Morning Run / Strength (Pixel Watch)",
                        "start_time": "07:00",
                        "end_time": "07:45",
                        "category": "workout",
                        "source": "demo",
                    }
                )
            # Early standup / class on Tue/Thu
            if weekday in (1, 3):
                events.append(
                    {
                        "id": f"demo-{iso}-early",
                        "date": iso,
                        "title": "Early Team Standup & Planning",
                        "start_time": "08:30",
                        "end_time": "09:30",
                        "category": "work",
                        "source": "demo",
                    }
                )
            # Regular afternoon meetings
            events.append(
                {
                    "id": f"demo-{iso}-sync",
                    "date": iso,
                    "title": "Product Design Review",
                    "start_time": "14:00",
                    "end_time": "15:00",
                    "category": "work",
                    "source": "demo",
                }
            )
        if late_work_day:
            events.append(
                {
                    "id": f"demo-{iso}-late",
                    "date": iso,
                    "title": "Late Evening Deep Work / Writing Sprint",
                    "start_time": "21:30",
                    "end_time": "23:45",
                    "category": "late_work",
                    "source": "demo",
                }
            )
        if i == 11:
            events.append(
                {
                    "id": f"demo-{iso}-flight",
                    "date": iso,
                    "title": "Flight: Red-Eye Departure (Timezone Shift)",
                    "start_time": "19:30",
                    "end_time": "23:30",
                    "category": "travel",
                    "source": "demo",
                }
            )
        if i == 14:
            events.append(
                {
                    "id": f"demo-{iso}-return",
                    "date": iso,
                    "title": "Return Flight Home",
                    "start_time": "16:00",
                    "end_time": "21:00",
                    "category": "travel",
                    "source": "demo",
                }
            )

    # Also add tomorrow's calendar events so Morning/Evening Briefings can plan ahead!
    tomorrow = (today + timedelta(days=1)).isoformat()
    events.extend(
        [
            {
                "id": f"demo-{tomorrow}-workout",
                "date": tomorrow,
                "title": "Morning Zone 2 Run",
                "start_time": "07:00",
                "end_time": "07:45",
                "category": "workout",
                "source": "demo",
            },
            {
                "id": f"demo-{tomorrow}-early",
                "date": tomorrow,
                "title": "Architecture Sync",
                "start_time": "09:00",
                "end_time": "10:00",
                "category": "work",
                "source": "demo",
            },
            {
                "id": f"demo-{tomorrow}-focus",
                "date": tomorrow,
                "title": "Deep Focus Block",
                "start_time": "13:30",
                "end_time": "15:30",
                "category": "work",
                "source": "demo",
            },
        ]
    )

    return metrics, events


def seed_demo_data_if_empty(db_path: Optional[Path] = None, force: bool = False) -> bool:
    if not force and count_metrics(db_path) > 0:
        return False
    metrics, events = generate_demo_dataset()
    upsert_daily_metrics(metrics, db_path)
    upsert_calendar_events(events, db_path)

    if not list_experiments(db_path):
        start_exp = (date.today() - timedelta(days=6)).isoformat()
        create_experiment(
            name="No caffeine after 2:00 PM",
            hypothesis="Cutting afternoon caffeine improves sleep score, reduces awakenings, and boosts overnight HRV.",
            start_date=start_exp,
            target_metric="sleep_score",
            db_path=db_path,
        )
    return True
