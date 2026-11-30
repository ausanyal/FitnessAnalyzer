# PulseCoach — Pixel Watch Health Tracker & Gemini AI Coach

A local-first web dashboard and AI personal health coach for **Google Pixel Watch** data (via the **Google Health API v4**), **Google Calendar** schedule context, and **Gemini 4 Hydrogen (`gemini-4-hydrogen`)**.

Inspired by the Fitbit Air AI coaching workflow, PulseCoach establishes your personal 30-day baselines, detects physiological strain and circadian/travel shifts, correlates late-night calendar events and missed workouts against your watch logs, tracks personal habit experiments, and generates schedule-aware Morning & Evening Briefings.

## Features
- **Full Pixel Watch Telemetry**: Readiness Score, Sleep Score & Stages (Deep/REM/Light/Awake), Bedtime/Wake consistency, Resting Heart Rate (RHR), HRV (RMSSD), Breathing Rate, Skin Temperature Δ, Steps, and Active Zone Minutes.
- **Personal Baselines & Anomaly Detection**: Rolling 30-day averages, ±1 SD bands, z-scores, early illness/strain cluster alerts, and travel/timezone bedtime shift alerts.
- **Google Calendar Context**: Flags late-evening blocks pushing bedtime past target, scheduled workouts with low Active Zone Minutes, and plans tonight's bedtime around tomorrow's first event.
- **Gemini AI Health Coach**: Morning & Evening Briefings + stateful conversational coach powered by `gemini-4-hydrogen` (Gemini Interactions API).
- **Personal Habit Experiments & CSV Export**: Track experiments like *"No caffeine after 2:00 PM"* against your pre-experiment baseline, and export all metrics to CSV at any time.
- **Zero-dependency Python 3.9+ runtime**: Runs out of the box with no Node.js or pip installs required (optionally uses `google-genai>=3.5.0` if installed).

## Quick Start

```bash
python3 run.py
```

Then open **http://127.0.0.1:8765** in your browser. It launches immediately with a realistic 30-day Pixel Watch demo dataset so you can explore every chart, anomaly alert, and briefing right away.

## Connecting Your Live Pixel Watch & Gemini API Key

### 1. Gemini API Key (Live AI Coach)
1. Get an API key from [Google AI Studio](https://aistudio.google.com/apikey).
2. Either click **Settings & OAuth** in the top bar and paste your key, or copy `.env.example` to `.env` and set `GEMINI_API_KEY=...`.

### 2. Google Health API (Pixel Watch) & Google Calendar OAuth 2.0
1. Open [Google Cloud Console](https://console.cloud.google.com/) and create/select a project.
2. Enable **Google Health API** and **Google Calendar API**.
3. Configure the **OAuth consent screen** (External, add your Google account as a Test User).
4. Create an **OAuth 2.0 Client ID** (Application type: **Web application**) and add this Authorized Redirect URI:
   ```
   http://127.0.0.1:8765/auth/google/callback
   ```
5. Paste the **Client ID** and **Client Secret** in **Settings & OAuth** (or `.env`), click **Connect Google Health & Calendar**, and then click **Sync Google**.

## Running Tests

```bash
python3 -m unittest discover -s tests -v
```
