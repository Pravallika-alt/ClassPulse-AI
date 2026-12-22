# ClassPulse AI

**A Privacy-Preserving Multimodal Attendance and Classroom Engagement Intelligence Agent**

ClassPulse AI is a **100% offline, zero-dependency, full-stack web application** that automates classroom attendance, analyzes student engagement via on-device computer vision and audio signal processing (DSP), and produces actionable teaching insights using a multi-agent reasoning engine backed by a local SQLite database.

> **Zero raw media leaves RAM.** No raw video frames, face photographs, or raw PCM audio recordings are ever stored on disk or sent to any external server.

---

## Key Features

1. **Overview Dashboard**
   - Live KPIs: Attendance Rate, Multimodal Engagement Index, Privacy Compliance (100%), and Active AI Insights.
   - Interactive Canvas timeline showing engagement, attention, and Q&A bursts with hover tooltips.
   - Course-by-course comparison chart against target engagement benchmarks.
   - Actionable AI reasoning feed with one-click *Mark Applied* / *Dismiss*.

2. **Live Classroom Monitor (CV + Audio DSP + Privacy Shield)**
   - **Simulation Mode** (zero hardware needed): Instant synthetic classroom demo with anonymous silhouettes, live FFT spectrum, automated SHA-256 check-ins, and interactive event triggers (*Q&A Burst*, *Attention Dip*, *Group Activity Boost*).
   - **Live Webcam & Mic Mode**: Real in-browser processing via `getUserMedia` and Web Audio API `AnalyserNode` — applies real-time **Pixelate Blur**, **Edge Contours**, or **Zone Heatmap** privacy filters and extracts only scalar metrics (motion energy, zone occupancy, RMS dB, speaking ratio, ZCR).

3. **Smart Attendance Ledger**
   - Tracks attendance using salted SHA-256 anonymous tokens (`cp_hash_…`) generated on the backend — zero biometric photos stored.
   - Inline status toggle (`Present` / `Late` / `Absent`) persisted straight to SQLite.
   - Search, status filter, SVG donut breakdown, *Enroll Student* modal, and CSV export.

4. **Engagement Analytics**
   - Synchronized multi-series timeline (Engagement, Attention, Speaking Ratio, Q&A highlight bands).
   - Spatial zone engagement map (*Front / Middle / Back*) with k-anonymity smoothing.
   - Session phase breakdown (*Intro / Core I / Core II / Wrap-Up*) and audio dynamics profile.
   - Re-run AI agent analysis and export privacy-safe session report CSV.

5. **AI Reasoning Agent Hub**
   - Four cooperative offline agents:
     - **Vision Signal Agent** (spatial gaps, attention dips)
     - **Audio DSP Agent** (monologue ratio, Q&A lift, RMS/ZCR)
     - **Attendance Agent** (punctuality, late arrival clusters)
     - **Pedagogical Advisor** (benchmarking, lesson pacing)
   - **Offline Pedagogical Copilot**: Natural-language Q&A grounded directly in your local SQLite database.

6. **Privacy Vault & Architecture**
   - Hard-locked backend redaction middleware (`FORBIDDEN_MEDIA_KEYS`) that strips any raw video/audio fields before storage and records the event in `privacy_audit_log`.
   - Editable local policies (`edge_only_processing`, `k_anonymity_min_group`, `retention_days`).
   - One-click telemetry retention purge, immutable audit trail, and course catalog management.
   - Dark / Light theme toggle persisted locally.

---

## Architecture & Tech Stack

```text
Edge Capture (Webcam / Mic RAM or Simulator)
   └─► Privacy Filter (Pixelate / Edge / No PCM Recording)
          └─► Feature DSP (Motion, Zones, RMS dB, FFT, ZCR)
                 └─► Local Python REST API (http.server + ThreadingHTTPServer)
                        └─► SQLite Vault (data/classpulse.db, WAL mode)
                               └─► 4-Agent Offline Reasoning Engine
                                      └─► Offline SPA Dashboard (HTML/CSS/JS + Canvas/SVG)
```

| Layer | Technology | Notes |
| --- | --- | --- |
| **Frontend** | Vanilla HTML5, CSS3, ES6 JavaScript, Canvas & SVG | Zero build step, zero external CDNs, dark/light theme |
| **Backend** | Python 3.14 stdlib (`http.server`, `hashlib`, `csv`, `json`) | Zero `pip` installs required — works completely offline |
| **Database** | SQLite 3 (`data/classpulse.db`) | Auto-created & seeded on first run (3 courses, 50 seats, 6 sessions) |

---

## Project Structure

```text
TECHSPARKS/
├── run.py                  # One-command launcher (auto-opens browser)
├── backend/
│   ├── __init__.py
│   ├── server.py           # REST API + static file server
│   ├── database.py         # SQLite schema, WAL helper & seed data
│   ├── agent.py            # Multi-agent reasoning & offline copilot
│   └── privacy.py          # Salted SHA-256 hashing, media redaction, k-anonymity
├── frontend/
│   ├── index.html          # SPA shell, modals & inline SVG icons
│   ├── styles.css          # Dark obsidian + light theme design system
│   ├── charts.js           # Zero-dependency Canvas & SVG visualizations
│   └── app.js              # API client, live CV/DSP monitor & view controllers
└── data/
    ├── classpulse.db       # Local SQLite database (auto-generated)
    └── .device_salt        # Device-local cryptographic salt (auto-generated)
```

---

## Quick Start

Requires only **Python 3.10+** (no `npm`, no `pip install` needed).

```bash
python run.py
```

The server launches at **http://127.0.0.1:8080** and automatically opens in your browser.
Use `python run.py --no-browser` if you prefer to open the URL manually, or set `CLASSPULSE_PORT=9000` to change the port.

---

## Key REST API Endpoints

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/api/health` | Server & local SQLite status |
| `GET` | `/api/dashboard/overview` | KPIs, latest telemetry, course stats & top insights |
| `GET` / `POST` | `/api/courses` | List or create courses |
| `GET` / `POST` / `DELETE` | `/api/students` | Manage students with salted SHA-256 tokens |
| `GET` / `POST` | `/api/sessions` | List or start live/simulated sessions |
| `POST` | `/api/sessions/:id/telemetry` | Ingest redacted CV + Audio DSP frame metrics |
| `POST` | `/api/sessions/:id/end` | Complete session & trigger multi-agent reasoning |
| `GET` / `POST` | `/api/sessions/:id/attendance` | Read or update attendance records |
| `GET` / `PATCH` | `/api/insights` | Filter or update insight status (`applied`/`dismissed`) |
| `POST` | `/api/insights/analyze/:id` | Re-run the 4 offline reasoning agents |
| `POST` | `/api/agent/ask` | Query the SQLite-grounded offline copilot |
| `GET` / `POST` | `/api/privacy/status`, `/api/privacy/settings` | Inspect footprint & save policies |
| `GET` | `/api/privacy/audit` | Fetch immutable privacy audit log |
| `POST` | `/api/privacy/purge` | Purge expired telemetry frames |
| `GET` | `/api/export/session/:id` | Download privacy-safe session CSV |
| `GET` | `/api/export/attendance/:id` | Download anonymized attendance CSV |
