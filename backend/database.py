"""Local SQLite database schema, thread-safe connection helper, and realistic seed data."""

from __future__ import annotations

import json
import math
import random
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator

from .privacy import (
    DEFAULT_PRIVACY_SETTINGS,
    generate_anonymized_hash,
    get_or_create_salt,
    utc_now_iso,
)

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "classpulse.db"
SALT_PATH = DATA_DIR / ".device_salt"


def get_salt() -> str:
    return get_or_create_salt(str(SALT_PATH))


@contextmanager
def get_conn() -> Iterator[sqlite3.Connection]:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS courses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL,
                instructor TEXT NOT NULL,
                schedule TEXT NOT NULL,
                room TEXT NOT NULL,
                target_engagement REAL NOT NULL DEFAULT 75.0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS students (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_code TEXT NOT NULL,
                display_name TEXT NOT NULL,
                course_id INTEGER NOT NULL,
                anonymized_hash TEXT NOT NULL,
                seat_zone TEXT NOT NULL DEFAULT 'Middle',
                consent_status TEXT NOT NULL DEFAULT 'Verified',
                created_at TEXT NOT NULL,
                UNIQUE(student_code, course_id),
                FOREIGN KEY (course_id) REFERENCES courses(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                course_id INTEGER NOT NULL,
                topic TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'scheduled',
                mode TEXT NOT NULL DEFAULT 'simulation',
                started_at TEXT,
                ended_at TEXT,
                duration_minutes INTEGER NOT NULL DEFAULT 50,
                avg_engagement REAL NOT NULL DEFAULT 0.0,
                avg_attention REAL NOT NULL DEFAULT 0.0,
                avg_participation REAL NOT NULL DEFAULT 0.0,
                noise_db_avg REAL NOT NULL DEFAULT 0.0,
                speaking_ratio REAL NOT NULL DEFAULT 0.0,
                attendance_rate REAL NOT NULL DEFAULT 0.0,
                privacy_mode TEXT NOT NULL DEFAULT 'pixelate',
                created_at TEXT NOT NULL,
                FOREIGN KEY (course_id) REFERENCES courses(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS attendance (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER NOT NULL,
                student_id INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'absent',
                check_in_time TEXT,
                verification_method TEXT NOT NULL DEFAULT 'CV Hash Match',
                confidence REAL NOT NULL DEFAULT 0.0,
                notes TEXT DEFAULT '',
                UNIQUE(session_id, student_id),
                FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE,
                FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS telemetry_frames (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER NOT NULL,
                recorded_at TEXT NOT NULL,
                minute_mark REAL NOT NULL,
                engagement_score REAL NOT NULL,
                attention_score REAL NOT NULL,
                posture_score REAL NOT NULL,
                motion_index REAL NOT NULL,
                head_count_est INTEGER NOT NULL,
                audio_rms_db REAL NOT NULL,
                speaking_ratio REAL NOT NULL,
                silence_ratio REAL NOT NULL,
                zcr REAL NOT NULL,
                spectral_energy REAL NOT NULL,
                q_and_a_flag INTEGER NOT NULL DEFAULT 0,
                zone_front REAL NOT NULL,
                zone_middle REAL NOT NULL,
                zone_back REAL NOT NULL,
                privacy_redacted INTEGER NOT NULL DEFAULT 1,
                FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS insights (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER,
                course_id INTEGER,
                agent_source TEXT NOT NULL,
                category TEXT NOT NULL,
                severity TEXT NOT NULL,
                title TEXT NOT NULL,
                observation TEXT NOT NULL,
                recommendation TEXT NOT NULL,
                evidence_json TEXT NOT NULL DEFAULT '{}',
                confidence REAL NOT NULL DEFAULT 0.85,
                status TEXT NOT NULL DEFAULT 'active',
                created_at TEXT NOT NULL,
                FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE SET NULL,
                FOREIGN KEY (course_id) REFERENCES courses(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS privacy_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS privacy_audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_type TEXT NOT NULL,
                actor TEXT NOT NULL,
                detail TEXT NOT NULL,
                records_affected INTEGER NOT NULL DEFAULT 0,
                verified_no_raw_media INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_telemetry_session ON telemetry_frames(session_id, minute_mark);
            CREATE INDEX IF NOT EXISTS idx_attendance_session ON attendance(session_id);
            CREATE INDEX IF NOT EXISTS idx_insights_session ON insights(session_id, status);
            CREATE INDEX IF NOT EXISTS idx_students_course ON students(course_id);
            """
        )

        # Ensure default privacy settings exist
        now = utc_now_iso()
        for key, value in DEFAULT_PRIVACY_SETTINGS.items():
            conn.execute(
                "INSERT OR IGNORE INTO privacy_settings (key, value, updated_at) VALUES (?, ?, ?)",
                (key, value, now),
            )

        count = conn.execute("SELECT COUNT(*) FROM courses").fetchone()[0]
        if count == 0:
            _seed_data(conn)


def log_privacy_event(
    conn: sqlite3.Connection,
    event_type: str,
    actor: str,
    detail: str,
    records_affected: int = 0,
    verified_no_raw_media: bool = True,
) -> None:
    conn.execute(
        """
        INSERT INTO privacy_audit_log
            (event_type, actor, detail, records_affected, verified_no_raw_media, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (event_type, actor, detail, int(records_affected), 1 if verified_no_raw_media else 0, utc_now_iso()),
    )


def _seed_data(conn: sqlite3.Connection) -> None:
    rng = random.Random(42)
    salt = get_salt()
    now_dt = datetime.now(timezone.utc).replace(microsecond=0)

    courses_seed = [
        ("CS-301", "Machine Learning Systems", "Dr. Maya Lin", "Mon / Wed 10:00", "Hall B-204", 78.0),
        ("CS-240", "Computer Vision & Signals", "Prof. Arjun Nair", "Tue / Thu 13:30", "Lab A-112", 76.0),
        ("DS-180", "Data Ethics & Privacy", "Dr. Elena Vance", "Fri 09:30", "Seminar C-305", 80.0),
    ]

    course_ids: list[int] = []
    for code, name, instructor, schedule, room, target in courses_seed:
        cur = conn.execute(
            """
            INSERT INTO courses (code, name, instructor, schedule, room, target_engagement, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (code, name, instructor, schedule, room, target, (now_dt - timedelta(days=30)).isoformat()),
        )
        course_ids.append(int(cur.lastrowid))

    roster_names = [
        "Aarav Sharma", "Priya Patel", "Liam O'Connor", "Sophia Chen", "Noah Martinez",
        "Ananya Iyer", "Lucas Kim", "Zoya Khan", "Ethan Brooks", "Mei-Ling Wu",
        "Rohan Verma", "Olivia Grant", "Kabir Das", "Hannah Ali", "Mateo Silva",
        "Ishita Roy", "Daniel Park", "Amara Okafor", "Devika Menon", "Chloe Dubois",
        "Vikram Rao", "Nadia Hassan", "Benjamin Cole", "Tanvi Kulkarni",
    ]

    students_by_course: dict[int, list[tuple[int, str]]] = {}
    for c_idx, course_id in enumerate(course_ids):
        students_by_course[course_id] = []
        # 18 students per course for rich analytics
        count = 18 if c_idx < 2 else 14
        for s_idx in range(count):
            name = roster_names[(s_idx + c_idx * 5) % len(roster_names)]
            code = f"STU-{c_idx + 1}{s_idx + 101}"
            zone = "Front" if s_idx < 6 else ("Middle" if s_idx < 12 else "Back")
            token = generate_anonymized_hash(code, course_id, salt)
            cur = conn.execute(
                """
                INSERT INTO students
                    (student_code, display_name, course_id, anonymized_hash, seat_zone, consent_status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (code, name, course_id, token, zone, "Verified", (now_dt - timedelta(days=28)).isoformat()),
            )
            students_by_course[course_id].append((int(cur.lastrowid), zone))

    sessions_plan = [
        # (course_idx, topic, days_ago, duration_min, profile)
        (0, "Gradient Descent & Optimization Landscapes", 12, 50, "steady"),
        (0, "Regularization, Bias-Variance & Ensembles", 7, 50, "dip_mid"),
        (0, "Transformer Attention Mechanisms (Lab)", 2, 50, "high_qa"),
        (1, "Spatial Filtering & Edge Detection", 9, 50, "steady"),
        (1, "Audio FFT, Mel Bands & VAD Pipelines", 4, 50, "dip_late"),
        (2, "Differential Privacy & k-Anonymity", 3, 45, "high_qa"),
    ]

    seeded_session_ids: list[int] = []
    for c_idx, topic, days_ago, duration, profile in sessions_plan:
        course_id = course_ids[c_idx]
        start_dt = now_dt - timedelta(days=days_ago, hours=2)
        end_dt = start_dt + timedelta(minutes=duration)
        cur = conn.execute(
            """
            INSERT INTO sessions
                (course_id, topic, status, mode, started_at, ended_at, duration_minutes, privacy_mode, created_at)
            VALUES (?, ?, 'completed', 'simulation', ?, ?, ?, 'pixelate', ?)
            """,
            (course_id, topic, start_dt.isoformat(), end_dt.isoformat(), duration, start_dt.isoformat()),
        )
        session_id = int(cur.lastrowid)
        seeded_session_ids.append(session_id)

        # Seed attendance
        s_list = students_by_course[course_id]
        present_or_late = 0
        for idx, (student_id, _zone) in enumerate(s_list):
            roll = rng.random()
            if profile == "high_qa":
                status = "present" if roll < 0.88 else ("late" if roll < 0.96 else "absent")
            elif profile == "dip_mid":
                status = "present" if roll < 0.72 else ("late" if roll < 0.89 else "absent")
            else:
                status = "present" if roll < 0.80 else ("late" if roll < 0.92 else "absent")

            if status == "present":
                offset = rng.randint(0, 4)
                checkin = (start_dt + timedelta(minutes=offset)).strftime("%H:%M:%S")
                conf = round(rng.uniform(0.91, 0.99), 2)
                method = "CV Hash Match"
                present_or_late += 1
            elif status == "late":
                offset = rng.randint(9, 19)
                checkin = (start_dt + timedelta(minutes=offset)).strftime("%H:%M:%S")
                conf = round(rng.uniform(0.86, 0.96), 2)
                method = "CV Hash Match"
                present_or_late += 1
            else:
                checkin = None
                conf = 0.0
                method = "No Match"

            conn.execute(
                """
                INSERT INTO attendance
                    (session_id, student_id, status, check_in_time, verification_method, confidence, notes)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (session_id, student_id, status, checkin, method, conf, "Late arrival cluster" if status == "late" else ""),
            )

        # Seed telemetry frames (1 frame every 2 minutes)
        eng_vals, att_vals, part_vals, db_vals, speak_vals = [], [], [], [], []
        for m in range(0, duration + 1, 2):
            t_norm = m / max(1, duration)
            q_and_a = 0

            if profile == "steady":
                base_att = 82 - 10 * t_norm + 5 * math.sin(t_norm * math.pi * 2)
                speak = 0.62 - 0.08 * math.sin(t_norm * math.pi)
                if 32 <= m <= 40:
                    q_and_a = 1
                    base_att += 10
                    speak = 0.42
            elif profile == "dip_mid":
                base_att = 80 - 24 * math.exp(-((t_norm - 0.56) ** 2) / 0.03)
                speak = 0.84 if 0.25 <= t_norm <= 0.72 else 0.52
                if 40 <= m <= 44:
                    q_and_a = 1
                    base_att += 14
                    speak = 0.38
            elif profile == "dip_late":
                base_att = 84 - 28 * max(0.0, (t_norm - 0.50) / 0.50)
                speak = 0.80 if t_norm > 0.48 else 0.55
                if 16 <= m <= 22:
                    q_and_a = 1
                    base_att += 8
            else:  # high_qa
                base_att = 86 + 6 * math.sin(t_norm * math.pi * 3)
                speak = 0.50 + 0.10 * math.cos(t_norm * math.pi * 2)
                if (12 <= m <= 18) or (30 <= m <= 38):
                    q_and_a = 1
                    base_att += 8
                    speak = 0.36

            att = max(38.0, min(98.0, base_att + rng.uniform(-3.5, 3.5)))
            posture = max(42.0, min(97.0, att + rng.uniform(-4.0, 5.0)))
            motion = round(max(0.08, min(0.95, 0.35 + (0.28 if q_and_a else 0.0) + rng.uniform(-0.10, 0.12))), 3)
            part = max(35.0, min(98.0, (55 + (28 if q_and_a else 0)) + (1 - speak) * 28 + rng.uniform(-5, 5)))
            eng = max(38.0, min(98.0, 0.52 * att + 0.30 * part + 0.18 * posture))

            zone_front = max(40.0, min(99.0, eng + rng.uniform(5.0, 11.0)))
            zone_mid = max(38.0, min(97.0, eng + rng.uniform(-2.0, 4.0)))
            # Deliberate back-row gap on dip profiles to showcase agent findings
            back_offset = -18.0 if profile in ("dip_mid", "dip_late") else -8.0
            zone_back = max(32.0, min(93.0, eng + back_offset + rng.uniform(-4.0, 3.0)))

            rms_db = round(max(34.0, min(78.0, 52 + (11 if q_and_a else 0) + (speak - 0.5) * 12 + rng.uniform(-3, 3))), 1)
            speak_ratio = round(max(0.15, min(0.95, speak + rng.uniform(-0.04, 0.04))), 2)
            silence_ratio = round(max(0.04, min(0.82, 1.0 - speak_ratio)), 2)
            zcr = round(max(0.02, min(0.28, 0.07 + (0.06 if q_and_a else 0.0) + rng.uniform(-0.015, 0.02))), 3)
            spectral = round(max(0.20, min(0.95, 0.45 + (0.25 if q_and_a else 0.0) + rng.uniform(-0.08, 0.08))), 3)
            head_est = max(len(s_list) - 4, min(len(s_list), present_or_late + rng.randint(-1, 0)))

            rec_at = (start_dt + timedelta(minutes=m)).isoformat()
            conn.execute(
                """
                INSERT INTO telemetry_frames (
                    session_id, recorded_at, minute_mark, engagement_score, attention_score,
                    posture_score, motion_index, head_count_est, audio_rms_db, speaking_ratio,
                    silence_ratio, zcr, spectral_energy, q_and_a_flag, zone_front, zone_middle,
                    zone_back, privacy_redacted
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                """,
                (
                    session_id, rec_at, float(m), round(eng, 1), round(att, 1), round(posture, 1),
                    motion, head_est, rms_db, speak_ratio, silence_ratio, zcr, spectral,
                    q_and_a, round(zone_front, 1), round(zone_mid, 1), round(zone_back, 1),
                ),
            )
            eng_vals.append(eng)
            att_vals.append(att)
            part_vals.append(part)
            db_vals.append(rms_db)
            speak_vals.append(speak_ratio)

        att_rate = round((present_or_late / max(1, len(s_list))) * 100.0, 1)
        conn.execute(
            """
            UPDATE sessions
            SET avg_engagement = ?, avg_attention = ?, avg_participation = ?,
                noise_db_avg = ?, speaking_ratio = ?, attendance_rate = ?
            WHERE id = ?
            """,
            (
                round(sum(eng_vals) / len(eng_vals), 1),
                round(sum(att_vals) / len(att_vals), 1),
                round(sum(part_vals) / len(part_vals), 1),
                round(sum(db_vals) / len(db_vals), 1),
                round(sum(speak_vals) / len(speak_vals), 2),
                att_rate,
                session_id,
            ),
        )

    # Seed realistic privacy audit trail
    log_privacy_event(
        conn, "SYSTEM_INIT", "Privacy Guard",
        "Initialized local SQLite vault with zero raw media retention policy.", 0, True
    )
    log_privacy_event(
        conn, "HASH_ENROLLMENT", "Attendance Agent",
        "Generated salted SHA-256 anonymous tokens for 50 enrolled seats across 3 courses. No photos stored.",
        50, True
    )
    log_privacy_event(
        conn, "EDGE_REDACTION", "Vision Pipeline",
        "Verified 100% of telemetry frames stripped visual payloads prior to local persistence.",
        len(seeded_session_ids) * 25, True
    )
    log_privacy_event(
        conn, "AUDIO_DSP_CHECK", "Audio DSP Agent",
        "Confirmed only RMS dB, ZCR, and speaking ratios saved; raw PCM audio discarded in RAM.",
        len(seeded_session_ids) * 25, True
    )

    # Run agent analysis on each seeded session
    from .agent import analyze_session_in_conn

    for s_id in seeded_session_ids:
        analyze_session_in_conn(conn, s_id, replace_existing=True)


def recalculate_session_summary(conn: sqlite3.Connection, session_id: int) -> dict:
    row = conn.execute(
        """
        SELECT
            COUNT(*) AS cnt,
            COALESCE(AVG(engagement_score), 0) AS avg_eng,
            COALESCE(AVG(attention_score), 0) AS avg_att,
            COALESCE(AVG(audio_rms_db), 0) AS avg_db,
            COALESCE(AVG(speaking_ratio), 0) AS avg_spk,
            COALESCE(AVG(CASE WHEN q_and_a_flag = 1 THEN 90 ELSE 45 + (1 - speaking_ratio) * 40 END), 0) AS avg_part
        FROM telemetry_frames
        WHERE session_id = ?
        """,
        (session_id,),
    ).fetchone()

    total_att = conn.execute("SELECT COUNT(*) FROM attendance WHERE session_id = ?", (session_id,)).fetchone()[0]
    present_att = conn.execute(
        "SELECT COUNT(*) FROM attendance WHERE session_id = ? AND status IN ('present', 'late')",
        (session_id,),
    ).fetchone()[0]
    att_rate = round((present_att / total_att) * 100.0, 1) if total_att else 0.0

    summary = {
        "avg_engagement": round(float(row["avg_eng"]), 1),
        "avg_attention": round(float(row["avg_att"]), 1),
        "avg_participation": round(float(row["avg_part"]), 1),
        "noise_db_avg": round(float(row["avg_db"]), 1),
        "speaking_ratio": round(float(row["avg_spk"]), 2),
        "attendance_rate": att_rate,
    }

    conn.execute(
        """
        UPDATE sessions
        SET avg_engagement = ?, avg_attention = ?, avg_participation = ?,
            noise_db_avg = ?, speaking_ratio = ?, attendance_rate = ?
        WHERE id = ?
        """,
        (
            summary["avg_engagement"],
            summary["avg_attention"],
            summary["avg_participation"],
            summary["noise_db_avg"],
            summary["speaking_ratio"],
            summary["attendance_rate"],
            session_id,
        ),
    )
    return summary
