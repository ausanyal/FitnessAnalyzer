"""Unit tests for PulseCoach backend (DB, demo dataset, baselines, anomaly detection, CSV, briefings)."""

import tempfile
import unittest
from pathlib import Path

from backend.analytics import (
    analyze_calendar_correlations,
    compute_baselines,
    compute_derivatives,
    detect_anomalies,
    evaluate_experiments,
    export_ai_dossier,
    export_metrics_csv,
)
from backend.database import (
    create_experiment,
    get_calendar_events,
    get_daily_metrics,
    init_db,
    list_experiments,
)
from backend.demo_data import seed_demo_data_if_empty
from backend.gemini_coach import generate_briefing


class TestHealthTrackerBackend(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "test.db"
        init_db(self.db_path)
        seed_demo_data_if_empty(self.db_path)

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_demo_seeding_and_baselines(self) -> None:
        rows = get_daily_metrics(days=30, db_path=self.db_path)
        self.assertEqual(len(rows), 30)

        baselines = compute_baselines(rows)
        for key in ("readiness_score", "sleep_score", "resting_hr", "hrv_rmssd", "breathing_rate", "skin_temp_delta"):
            self.assertIn(key, baselines)
            self.assertIn("mean", baselines[key])
            self.assertIn("std", baselines[key])

    def test_anomaly_detection_flags_strain_and_shift(self) -> None:
        rows = get_daily_metrics(days=30, db_path=self.db_path)
        baselines = compute_baselines(rows)
        anomalies = detect_anomalies(rows, baselines)
        types = {a["type"] for a in anomalies}
        self.assertIn("physiological_strain", types)

    def test_calendar_correlations(self) -> None:
        rows = get_daily_metrics(days=30, db_path=self.db_path)
        events = get_calendar_events(db_path=self.db_path)
        corr = analyze_calendar_correlations(rows, events, target_bedtime="23:00")
        self.assertTrue(len(corr["late_evening_impacts"]) >= 1)
        self.assertTrue(len(corr["tomorrow_events"]) >= 1)

    def test_experiment_evaluation(self) -> None:
        rows = get_daily_metrics(days=30, db_path=self.db_path)
        exps = evaluate_experiments(rows, list_experiments(self.db_path))
        self.assertEqual(len(exps), 1)
        self.assertIsNotNone(exps[0]["before_avg"])
        self.assertIsNotNone(exps[0]["during_avg"])
        self.assertGreater(exps[0]["days_tracked"], 0)

        # Create a second experiment
        created = create_experiment(
            name="Morning sunlight 15m",
            hypothesis="Improves readiness",
            start_date=rows[-3]["date"],
            target_metric="readiness_score",
            db_path=self.db_path,
        )
        self.assertEqual(created["status"], "active")

    def test_csv_export_and_local_briefing(self) -> None:
        rows = get_daily_metrics(days=30, db_path=self.db_path)
        csv_text = export_metrics_csv(rows)
        lines = csv_text.strip().splitlines()
        self.assertEqual(len(lines), 31)  # header + 30 rows
        self.assertIn("hrv_rmssd", lines[0])

        baselines = compute_baselines(rows)
        anomalies = detect_anomalies(rows, baselines)
        events = get_calendar_events(db_path=self.db_path)
        corr = analyze_calendar_correlations(rows, events)
        exps = evaluate_experiments(rows, list_experiments(self.db_path))

        content, model = generate_briefing("morning", rows, baselines, anomalies, corr, exps)
        self.assertIn("Morning Health Briefing", content)
        self.assertEqual(model, "local-preview")

    def test_advanced_derivatives_and_ai_dossier(self) -> None:
        rows = get_daily_metrics(days=30, db_path=self.db_path)
        baselines = compute_baselines(rows)
        deriv = compute_derivatives(rows, baselines, target_sleep_hours=7.5)
        self.assertIn("acwr", deriv)
        self.assertIn("autonomic", deriv)
        self.assertIn("sleep_circadian", deriv)
        self.assertIn("illness_radar", deriv)
        self.assertEqual(len(deriv["biometric_radar"]), 6)
        self.assertGreater(len(deriv["personal_correlations"]), 0)

        anomalies = detect_anomalies(rows, baselines)
        exps = evaluate_experiments(rows, list_experiments(self.db_path))
        dossier = export_ai_dossier(rows, baselines, deriv, anomalies, exps)
        self.assertIn("Training Load (ACWR)", dossier)
        self.assertIn("Allostatic Load / Illness Radar", dossier)


if __name__ == "__main__":
    unittest.main()
