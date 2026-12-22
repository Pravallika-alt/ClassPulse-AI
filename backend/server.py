"""ClassPulse AI offline HTTP REST API + static file server (Python stdlib + SQLite)."""

from __future__ import annotations

import csv
import io
import json
import mimetypes
import os
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from .agent import analyze_session_in_conn, answer_educator_question
from .database import DB_PATH, get_conn, get_salt, init_db, log_privacy_event, recalculate_session_summary
from .privacy import (
    apply_k_anonymity,
    generate_anonymized_hash,
    sanitize_telemetry_payload,
    utc_now_iso,
)

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"

mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("image/svg+xml", ".svg")


def _row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def _rows_to_list(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    return [dict(r) for r in rows]


class ClassPulseHandler(BaseHTTPRequestHandler):
    server_version = "ClassPulseAI/1.0-offline"

    def log_message(self, format: str, *args: Any) -> None:
        # Concise server logging
        print(f"[{datetime.now().strftime('%H:%M:%S')}] {format % args}")

    # ---------- Helpers ----------
    def _send_json(self, data: Any, status: int = 200) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PATCH, DELETE, OPTIONS")
        self.end_headers()
        self.wfile.write(body)

    def _send_csv(self, filename: str, content: str) -> None:
        body = content.encode("utf-8-sig")
        self.send_response(200)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_error(self, message: str, status: int = 400) -> None:
        self._send_json({"error": message}, status=status)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length <= 0:
            return {}
        if length > 2 * 1024 * 1024:
            raise ValueError("Payload too large (max 2MB)")
        raw = self.rfile.read(length)
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("JSON body must be an object")
        return data

    def _serve_static(self, path: str) -> None:
        clean = unquote(path.split("?", 1)[0]).lstrip("/")
        if not clean:
            clean = "index.html"
        target = (FRONTEND_DIR / clean).resolve()
        # Prevent path traversal
        if not str(target).startswith(str(FRONTEND_DIR.resolve())) or not target.is_file():
            # SPA fallback to index.html for clean routes
            if "." not in Path(clean).name:
                target = FRONTEND_DIR / "index.html"
            else:
                self._send_error("File not found", 404)
                return
        mime, _ = mimetypes.guess_type(str(target))
        content = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", f"{mime or 'application/octet-stream'}; charset=utf-8" if (mime or "").startswith(("text/", "application/javascript", "application/json", "image/svg")) else (mime or "application/octet-stream"))
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(content)

    # ---------- HTTP Verbs ----------
    def do_OPTIONS(self) -> None:
        self.send_response(HTTPStatus.NO_CONTENT)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PATCH, DELETE, OPTIONS")
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)
        try:
            if not path.startswith("/api/"):
                self._serve_static(path)
                return
            self._handle_get_api(path, qs)
        except Exception as exc:
            self._send_error(f"Server error: {exc}", 500)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            body = self._read_json()
            self._handle_post_api(path, body)
        except json.JSONDecodeError:
            self._send_error("Invalid JSON payload", 400)
        except ValueError as exc:
            self._send_error(str(exc), 400)
        except sqlite3.IntegrityError as exc:
            self._send_error(f"Constraint violation: {exc}", 409)
        except Exception as exc:
            self._send_error(f"Server error: {exc}", 500)

    def do_PATCH(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            body = self._read_json()
            self._handle_patch_api(path, body)
        except ValueError as exc:
            self._send_error(str(exc), 400)
        except Exception as exc:
            self._send_error(f"Server error: {exc}", 500)

    def do_DELETE(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            self._handle_delete_api(path)
        except Exception as exc:
            self._send_error(f"Server error: {exc}", 500)

    # ---------- GET Routes ----------
    def _handle_get_api(self, path: str, qs: dict[str, list[str]]) -> None:
        if path == "/api/health":
            db_bytes = DB_PATH.stat().st_size if DB_PATH.exists() else 0
            self._send_json({
                "status": "ok",
                "mode": "offline-local",
                "raw_media_bytes": 0,
                "db_size_kb": round(db_bytes / 1024.0, 1),
                "timestamp": utc_now_iso(),
            })
            return

        with get_conn() as conn:
            if path == "/api/dashboard/overview":
                courses = _rows_to_list(conn.execute("SELECT * FROM courses ORDER BY id ASC").fetchall())
                sessions = _rows_to_list(conn.execute(
                    """
                    SELECT s.*, c.code AS course_code, c.name AS course_name, c.target_engagement
                    FROM sessions s JOIN courses c ON c.id = s.course_id
                    ORDER BY COALESCE(s.started_at, s.created_at) DESC
                    """
                ).fetchall())
                student_count = conn.execute("SELECT COUNT(*) FROM students").fetchone()[0]
                telemetry_count = conn.execute("SELECT COUNT(*) FROM telemetry_frames").fetchone()[0]
                active_insights = _rows_to_list(conn.execute(
                    """
                    SELECT i.*, c.code AS course_code, s.topic AS session_topic
                    FROM insights i
                    LEFT JOIN courses c ON c.id = i.course_id
                    LEFT JOIN sessions s ON s.id = i.session_id
                    WHERE i.status = 'active'
                    ORDER BY CASE i.severity WHEN 'critical' THEN 0 WHEN 'warning' THEN 1 ELSE 2 END, i.id DESC
                    LIMIT 6
                    """
                ).fetchall())
                avg_att_rate = round(sum(s["attendance_rate"] for s in sessions) / len(sessions), 1) if sessions else 0.0
                avg_eng = round(sum(s["avg_engagement"] for s in sessions) / len(sessions), 1) if sessions else 0.0
                latest_session = sessions[0] if sessions else None
                latest_frames = []
                if latest_session:
                    latest_frames = _rows_to_list(conn.execute(
                        "SELECT * FROM telemetry_frames WHERE session_id = ? ORDER BY minute_mark ASC",
                        (latest_session["id"],),
                    ).fetchall())
                total_active_insights = conn.execute(
                    "SELECT COUNT(*) FROM insights WHERE status = 'active'"
                ).fetchone()[0]
                course_stats = _rows_to_list(conn.execute(
                    """
                    SELECT c.id, c.code, c.name, c.target_engagement,
                           COUNT(DISTINCT st.id) AS student_count,
                           COUNT(DISTINCT s.id) AS session_count,
                           COALESCE(ROUND(AVG(s.avg_engagement), 1), 0) AS avg_engagement,
                           COALESCE(ROUND(AVG(s.attendance_rate), 1), 0) AS avg_attendance
                    FROM courses c
                    LEFT JOIN students st ON st.course_id = c.id
                    LEFT JOIN sessions s ON s.course_id = c.id
                    GROUP BY c.id
                    ORDER BY c.id ASC
                    """
                ).fetchall())
                self._send_json({
                    "kpis": {
                        "attendance_rate": avg_att_rate,
                        "engagement_index": avg_eng,
                        "privacy_score": 100,
                        "active_insights": total_active_insights,
                        "total_students": student_count,
                        "total_sessions": len(sessions),
                        "total_courses": len(courses),
                        "telemetry_frames": telemetry_count,
                    },
                    "latest_session": latest_session,
                    "latest_telemetry": latest_frames,
                    "recent_sessions": sessions[:6],
                    "course_stats": course_stats,
                    "active_insights": active_insights,
                })
                return

            if path == "/api/courses":
                rows = _rows_to_list(conn.execute(
                    """
                    SELECT c.*,
                           COUNT(DISTINCT st.id) AS student_count,
                           COUNT(DISTINCT s.id) AS session_count,
                           COALESCE(ROUND(AVG(s.avg_engagement), 1), 0) AS avg_engagement,
                           COALESCE(ROUND(AVG(s.attendance_rate), 1), 0) AS avg_attendance
                    FROM courses c
                    LEFT JOIN students st ON st.course_id = c.id
                    LEFT JOIN sessions s ON s.course_id = c.id
                    GROUP BY c.id
                    ORDER BY c.id ASC
                    """
                ).fetchall())
                self._send_json({"courses": rows})
                return

            if path == "/api/students":
                course_id = qs.get("course_id", [None])[0]
                if course_id:
                    rows = _rows_to_list(conn.execute(
                        """
                        SELECT st.*, c.code AS course_code, c.name AS course_name
                        FROM students st JOIN courses c ON c.id = st.course_id
                        WHERE st.course_id = ?
                        ORDER BY st.student_code ASC
                        """,
                        (int(course_id),),
                    ).fetchall())
                else:
                    rows = _rows_to_list(conn.execute(
                        """
                        SELECT st.*, c.code AS course_code, c.name AS course_name
                        FROM students st JOIN courses c ON c.id = st.course_id
                        ORDER BY c.code ASC, st.student_code ASC
                        """
                    ).fetchall())
                self._send_json({"students": rows})
                return

            if path == "/api/sessions":
                course_id = qs.get("course_id", [None])[0]
                if course_id:
                    rows = _rows_to_list(conn.execute(
                        """
                        SELECT s.*, c.code AS course_code, c.name AS course_name, c.target_engagement,
                               (SELECT COUNT(*) FROM telemetry_frames tf WHERE tf.session_id = s.id) AS frame_count
                        FROM sessions s JOIN courses c ON c.id = s.course_id
                        WHERE s.course_id = ?
                        ORDER BY COALESCE(s.started_at, s.created_at) DESC
                        """,
                        (int(course_id),),
                    ).fetchall())
                else:
                    rows = _rows_to_list(conn.execute(
                        """
                        SELECT s.*, c.code AS course_code, c.name AS course_name, c.target_engagement,
                               (SELECT COUNT(*) FROM telemetry_frames tf WHERE tf.session_id = s.id) AS frame_count
                        FROM sessions s JOIN courses c ON c.id = s.course_id
                        ORDER BY COALESCE(s.started_at, s.created_at) DESC
                        """
                    ).fetchall())
                self._send_json({"sessions": rows})
                return

            m = re.fullmatch(r"/api/sessions/(\d+)", path)
            if m:
                sid = int(m.group(1))
                session = _row_to_dict(conn.execute(
                    """
                    SELECT s.*, c.code AS course_code, c.name AS course_name, c.instructor, c.room, c.target_engagement
                    FROM sessions s JOIN courses c ON c.id = s.course_id
                    WHERE s.id = ?
                    """,
                    (sid,),
                ).fetchone())
                if not session:
                    self._send_error("Session not found", 404)
                    return
                frames = _rows_to_list(conn.execute(
                    "SELECT * FROM telemetry_frames WHERE session_id = ? ORDER BY minute_mark ASC",
                    (sid,),
                ).fetchall())
                insights = _rows_to_list(conn.execute(
                    "SELECT * FROM insights WHERE session_id = ? ORDER BY CASE severity WHEN 'critical' THEN 0 WHEN 'warning' THEN 1 ELSE 2 END, id DESC",
                    (sid,),
                ).fetchall())
                att_summary = _row_to_dict(conn.execute(
                    """
                    SELECT
                        COUNT(*) AS total,
                        COALESCE(SUM(CASE WHEN status='present' THEN 1 ELSE 0 END), 0) AS present,
                        COALESCE(SUM(CASE WHEN status='late' THEN 1 ELSE 0 END), 0) AS late,
                        COALESCE(SUM(CASE WHEN status='absent' THEN 1 ELSE 0 END), 0) AS absent
                    FROM attendance WHERE session_id = ?
                    """,
                    (sid,),
                ).fetchone())
                self._send_json({
                    "session": session,
                    "telemetry": frames,
                    "insights": insights,
                    "attendance_summary": att_summary,
                })
                return

            m = re.fullmatch(r"/api/sessions/(\d+)/attendance", path)
            if m:
                sid = int(m.group(1))
                rows = _rows_to_list(conn.execute(
                    """
                    SELECT a.*, st.student_code, st.display_name, st.anonymized_hash, st.seat_zone, st.consent_status
                    FROM attendance a
                    JOIN students st ON st.id = a.student_id
                    WHERE a.session_id = ?
                    ORDER BY st.student_code ASC
                    """,
                    (sid,),
                ).fetchall())
                self._send_json({"attendance": rows})
                return

            if path == "/api/insights":
                status_filter = qs.get("status", [None])[0]
                severity_filter = qs.get("severity", [None])[0]
                session_filter = qs.get("session_id", [None])[0]
                clauses, params = [], []
                if status_filter and status_filter != "all":
                    clauses.append("i.status = ?")
                    params.append(status_filter)
                if severity_filter and severity_filter != "all":
                    clauses.append("i.severity = ?")
                    params.append(severity_filter)
                if session_filter and session_filter != "all":
                    clauses.append("i.session_id = ?")
                    params.append(int(session_filter))
                where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
                rows = _rows_to_list(conn.execute(
                    f"""
                    SELECT i.*, c.code AS course_code, s.topic AS session_topic
                    FROM insights i
                    LEFT JOIN courses c ON c.id = i.course_id
                    LEFT JOIN sessions s ON s.id = i.session_id
                    {where}
                    ORDER BY CASE i.severity WHEN 'critical' THEN 0 WHEN 'warning' THEN 1 ELSE 2 END, i.id DESC
                    """,
                    params,
                ).fetchall())
                agent_counts = _rows_to_list(conn.execute(
                    "SELECT agent_source, COUNT(*) AS count FROM insights GROUP BY agent_source"
                ).fetchall())
                self._send_json({"insights": rows, "agent_counts": agent_counts})
                return

            if path == "/api/privacy/status":
                settings_rows = conn.execute("SELECT key, value, updated_at FROM privacy_settings").fetchall()
                settings = {r["key"]: r["value"] for r in settings_rows}
                counts = {
                    "students_tokenized": conn.execute("SELECT COUNT(*) FROM students").fetchone()[0],
                    "telemetry_frames": conn.execute("SELECT COUNT(*) FROM telemetry_frames").fetchone()[0],
                    "attendance_records": conn.execute("SELECT COUNT(*) FROM attendance").fetchone()[0],
                    "audit_events": conn.execute("SELECT COUNT(*) FROM privacy_audit_log").fetchone()[0],
                    "raw_video_bytes": 0,
                    "raw_audio_bytes": 0,
                    "biometric_photos": 0,
                }
                db_bytes = DB_PATH.stat().st_size if DB_PATH.exists() else 0
                counts["sqlite_size_kb"] = round(db_bytes / 1024.0, 1)
                self._send_json({"settings": settings, "footprint": counts, "privacy_score": 100})
                return

            if path == "/api/privacy/audit":
                rows = _rows_to_list(conn.execute(
                    "SELECT * FROM privacy_audit_log ORDER BY id DESC LIMIT 100"
                ).fetchall())
                self._send_json({"audit_log": rows})
                return

            m = re.fullmatch(r"/api/export/session/(\d+)", path)
            if m:
                sid = int(m.group(1))
                session = conn.execute(
                    "SELECT s.*, c.code AS course_code, c.name AS course_name FROM sessions s JOIN courses c ON c.id = s.course_id WHERE s.id = ?",
                    (sid,),
                ).fetchone()
                if not session:
                    self._send_error("Session not found", 404)
                    return
                frames = conn.execute(
                    "SELECT * FROM telemetry_frames WHERE session_id = ? ORDER BY minute_mark ASC",
                    (sid,),
                ).fetchall()
                buf = io.StringIO()
                writer = csv.writer(buf)
                writer.writerow([
                    "minute_mark", "recorded_at", "engagement_score", "attention_score",
                    "posture_score", "motion_index", "head_count_est", "audio_rms_db",
                    "speaking_ratio", "silence_ratio", "zcr", "q_and_a_flag",
                    "zone_front", "zone_middle", "zone_back", "privacy_redacted",
                ])
                for f in frames:
                    writer.writerow([
                        f["minute_mark"], f["recorded_at"], f["engagement_score"], f["attention_score"],
                        f["posture_score"], f["motion_index"], f["head_count_est"], f["audio_rms_db"],
                        f["speaking_ratio"], f["silence_ratio"], f["zcr"], f["q_and_a_flag"],
                        f["zone_front"], f["zone_middle"], f["zone_back"], f["privacy_redacted"],
                    ])
                log_privacy_event(conn, "CSV_EXPORT", "Educator", f"Exported privacy-safe aggregated telemetry for session #{sid}.", len(frames), True)
                self._send_csv(f"classpulse_{session['course_code']}_session_{sid}_report.csv", buf.getvalue())
                return

            m = re.fullmatch(r"/api/export/attendance/(\d+)", path)
            if m:
                sid = int(m.group(1))
                session = conn.execute(
                    "SELECT s.*, c.code AS course_code FROM sessions s JOIN courses c ON c.id = s.course_id WHERE s.id = ?",
                    (sid,),
                ).fetchone()
                if not session:
                    self._send_error("Session not found", 404)
                    return
                rows = conn.execute(
                    """
                    SELECT st.student_code, st.display_name, st.anonymized_hash, st.seat_zone,
                           a.status, a.check_in_time, a.verification_method, a.confidence
                    FROM attendance a JOIN students st ON st.id = a.student_id
                    WHERE a.session_id = ?
                    ORDER BY st.student_code ASC
                    """,
                    (sid,),
                ).fetchall()
                buf = io.StringIO()
                writer = csv.writer(buf)
                writer.writerow(["student_code", "display_name", "anonymized_hash", "seat_zone", "status", "check_in_time", "verification_method", "confidence"])
                for r in rows:
                    writer.writerow([r["student_code"], r["display_name"], r["anonymized_hash"], r["seat_zone"], r["status"], r["check_in_time"] or "", r["verification_method"], r["confidence"]])
                log_privacy_event(conn, "CSV_EXPORT", "Educator", f"Exported anonymized attendance ledger for session #{sid}.", len(rows), True)
                self._send_csv(f"classpulse_{session['course_code']}_attendance_{sid}.csv", buf.getvalue())
                return

        self._send_error("Endpoint not found", 404)

    # ---------- POST Routes ----------
    def _handle_post_api(self, path: str, body: dict[str, Any]) -> None:
        with get_conn() as conn:
            if path == "/api/courses":
                code = str(body.get("code", "")).strip().upper()
                name = str(body.get("name", "")).strip()
                instructor = str(body.get("instructor", "Faculty")).strip()
                schedule = str(body.get("schedule", "TBD")).strip()
                room = str(body.get("room", "Room 101")).strip()
                target = float(body.get("target_engagement", 75.0))
                if not code or not name:
                    raise ValueError("Course code and name are required")
                cur = conn.execute(
                    """
                    INSERT INTO courses (code, name, instructor, schedule, room, target_engagement, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (code, name, instructor, schedule, room, max(40.0, min(98.0, target)), utc_now_iso()),
                )
                row = _row_to_dict(conn.execute("SELECT * FROM courses WHERE id = ?", (cur.lastrowid,)).fetchone())
                self._send_json({"course": row}, 201)
                return

            if path == "/api/students":
                student_code = str(body.get("student_code", "")).strip().upper()
                display_name = str(body.get("display_name", "")).strip()
                course_id = int(body.get("course_id", 0))
                seat_zone = str(body.get("seat_zone", "Middle")).strip()
                if seat_zone not in ("Front", "Middle", "Back"):
                    seat_zone = "Middle"
                if not student_code or not display_name or not course_id:
                    raise ValueError("student_code, display_name, and course_id are required")
                token = generate_anonymized_hash(student_code, course_id, get_salt())
                cur = conn.execute(
                    """
                    INSERT INTO students (student_code, display_name, course_id, anonymized_hash, seat_zone, consent_status, created_at)
                    VALUES (?, ?, ?, ?, ?, 'Verified', ?)
                    """,
                    (student_code, display_name, course_id, token, seat_zone, utc_now_iso()),
                )
                student_id = int(cur.lastrowid)
                # Attach absent entry to any active sessions for that course
                active_sessions = conn.execute(
                    "SELECT id FROM sessions WHERE course_id = ? AND status = 'active'",
                    (course_id,),
                ).fetchall()
                for s in active_sessions:
                    conn.execute(
                        "INSERT OR IGNORE INTO attendance (session_id, student_id, status, verification_method, confidence) VALUES (?, ?, 'absent', 'Pending', 0.0)",
                        (s["id"], student_id),
                    )
                log_privacy_event(
                    conn, "HASH_ENROLLMENT", "Attendance Agent",
                    f"Enrolled {student_code} using salted SHA-256 token ({token[:14]}...). Zero face photo stored.",
                    1, True,
                )
                row = _row_to_dict(conn.execute("SELECT * FROM students WHERE id = ?", (student_id,)).fetchone())
                self._send_json({"student": row}, 201)
                return

            if path == "/api/sessions":
                course_id = int(body.get("course_id", 0))
                topic = str(body.get("topic", "Classroom Session")).strip()
                mode = str(body.get("mode", "simulation")).strip()
                privacy_mode = str(body.get("privacy_mode", "pixelate")).strip()
                duration_minutes = int(body.get("duration_minutes", 50))
                if not course_id:
                    raise ValueError("course_id is required")
                now = utc_now_iso()
                cur = conn.execute(
                    """
                    INSERT INTO sessions
                        (course_id, topic, status, mode, started_at, duration_minutes, privacy_mode, created_at)
                    VALUES (?, ?, 'active', ?, ?, ?, ?, ?)
                    """,
                    (course_id, topic, mode, now, duration_minutes, privacy_mode, now),
                )
                session_id = int(cur.lastrowid)
                # Pre-populate attendance roster as absent/pending
                students = conn.execute("SELECT id FROM students WHERE course_id = ?", (course_id,)).fetchall()
                for st in students:
                    conn.execute(
                        "INSERT OR IGNORE INTO attendance (session_id, student_id, status, verification_method, confidence) VALUES (?, ?, 'absent', 'Awaiting Match', 0.0)",
                        (session_id, st["id"]),
                    )
                log_privacy_event(
                    conn, "SESSION_STARTED", "Privacy Guard",
                    f"Started {mode} session #{session_id} with '{privacy_mode}' redaction filter enabled.",
                    len(students), True,
                )
                row = _row_to_dict(conn.execute(
                    "SELECT s.*, c.code AS course_code, c.name AS course_name FROM sessions s JOIN courses c ON c.id = s.course_id WHERE s.id = ?",
                    (session_id,),
                ).fetchone())
                self._send_json({"session": row}, 201)
                return

            m = re.fullmatch(r"/api/sessions/(\d+)/end", path)
            if m:
                sid = int(m.group(1))
                conn.execute(
                    "UPDATE sessions SET status = 'completed', ended_at = ? WHERE id = ?",
                    (utc_now_iso(), sid),
                )
                summary = recalculate_session_summary(conn, sid)
                insights = analyze_session_in_conn(conn, sid, replace_existing=True)
                log_privacy_event(
                    conn, "SESSION_ENDED", "Pedagogical Advisor",
                    f"Completed session #{sid}. Ran multi-agent reasoning ({len(insights)} insights). Zero raw media saved.",
                    len(insights), True,
                )
                self._send_json({"session_id": sid, "summary": summary, "insights": insights})
                return

            m = re.fullmatch(r"/api/sessions/(\d+)/telemetry", path)
            if m:
                sid = int(m.group(1))
                clean, redacted_keys = sanitize_telemetry_payload(body)
                k_row = conn.execute("SELECT value FROM privacy_settings WHERE key = 'k_anonymity_min_group'").fetchone()
                k_min = int(k_row["value"]) if k_row else 5
                head_est = int(clean.get("head_count_est", 12))
                eng = float(clean.get("engagement_score", 70.0))
                att = float(clean.get("attention_score", eng))
                posture = float(clean.get("posture_score", att))
                motion = float(clean.get("motion_index", 0.3))
                audio_db = float(clean.get("audio_rms_db", 50.0))
                spk = float(clean.get("speaking_ratio", 0.55))
                sil = float(clean.get("silence_ratio", max(0.0, 1.0 - spk)))
                zcr = float(clean.get("zcr", 0.08))
                spectral = float(clean.get("spectral_energy", 0.5))
                qa_flag = 1 if clean.get("q_and_a_flag") else 0
                minute_mark = float(clean.get("minute_mark", 0.0))

                z_front = apply_k_anonymity(float(clean.get("zone_front", eng + 4)), head_est, k_min)
                z_mid = apply_k_anonymity(float(clean.get("zone_middle", eng)), head_est, k_min)
                z_back = apply_k_anonymity(float(clean.get("zone_back", eng - 6)), head_est, k_min)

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
                        sid, utc_now_iso(), round(minute_mark, 2), round(eng, 1), round(att, 1),
                        round(posture, 1), round(motion, 3), head_est, round(audio_db, 1),
                        round(spk, 2), round(sil, 2), round(zcr, 3), round(spectral, 3),
                        qa_flag, z_front, z_mid, z_back,
                    ),
                )
                if redacted_keys:
                    log_privacy_event(
                        conn, "MEDIA_STRIPPED", "Privacy Guard",
                        f"Blocked forbidden raw media keys ({', '.join(redacted_keys)}) on session #{sid}.",
                        len(redacted_keys), True,
                    )
                summary = recalculate_session_summary(conn, sid)
                self._send_json({"ok": True, "redacted_keys": redacted_keys, "summary": summary}, 201)
                return

            m = re.fullmatch(r"/api/sessions/(\d+)/attendance", path)
            if m:
                sid = int(m.group(1))
                student_id = int(body.get("student_id", 0))
                status = str(body.get("status", "present")).lower()
                if status not in ("present", "late", "absent"):
                    raise ValueError("status must be present, late, or absent")
                method = str(body.get("verification_method", "Manual Override"))
                confidence = float(body.get("confidence", 1.0 if status != "absent" else 0.0))
                checkin = body.get("check_in_time")
                if status != "absent" and not checkin:
                    checkin = datetime.now().strftime("%H:%M:%S")
                if status == "absent":
                    checkin = None
                    confidence = 0.0
                notes = str(body.get("notes", ""))
                conn.execute(
                    """
                    INSERT INTO attendance (session_id, student_id, status, check_in_time, verification_method, confidence, notes)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(session_id, student_id) DO UPDATE SET
                        status = excluded.status,
                        check_in_time = excluded.check_in_time,
                        verification_method = excluded.verification_method,
                        confidence = excluded.confidence,
                        notes = excluded.notes
                    """,
                    (sid, student_id, status, checkin, method, round(confidence, 2), notes),
                )
                summary = recalculate_session_summary(conn, sid)
                self._send_json({"ok": True, "summary": summary})
                return

            m = re.fullmatch(r"/api/insights/analyze/(\d+)", path)
            if m:
                sid = int(m.group(1))
                insights = analyze_session_in_conn(conn, sid, replace_existing=True)
                log_privacy_event(
                    conn, "AGENT_ANALYSIS", "Multi-Agent Engine",
                    f"Re-analyzed session #{sid} telemetry across 4 offline agents ({len(insights)} insights).",
                    len(insights), True,
                )
                self._send_json({"insights": insights})
                return

            if path == "/api/agent/ask":
                question = str(body.get("question", ""))
                sid = int(body["session_id"]) if body.get("session_id") else None
                reply = answer_educator_question(conn, question, sid)
                self._send_json(reply)
                return

            if path == "/api/privacy/settings":
                now = utc_now_iso()
                allowed_keys = {
                    "edge_only_processing",
                    "anonymized_hash_attendance",
                    "k_anonymity_min_group",
                    "retention_days",
                    "blur_mode_default",
                    "auto_audit_enabled",
                }
                updated = 0
                for key, val in body.items():
                    if key in allowed_keys:
                        conn.execute(
                            """
                            INSERT INTO privacy_settings (key, value, updated_at)
                            VALUES (?, ?, ?)
                            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                            """,
                            (key, str(val), now),
                        )
                        updated += 1
                # Hard-lock raw media off at backend level
                conn.execute(
                    "UPDATE privacy_settings SET value = 'false', updated_at = ? WHERE key IN ('store_raw_video', 'store_raw_audio')",
                    (now,),
                )
                log_privacy_event(
                    conn, "POLICY_UPDATE", "Administrator",
                    f"Updated {updated} privacy policy parameters. Raw video/audio storage remains hard-locked OFF.",
                    updated, True,
                )
                self._send_json({"ok": True, "updated": updated})
                return

            if path == "/api/privacy/purge":
                days = int(body.get("older_than_days", 30))
                cutoff = (datetime.now(timezone.utc) - timedelta(days=max(1, days))).isoformat()
                cur = conn.execute("DELETE FROM telemetry_frames WHERE recorded_at < ?", (cutoff,))
                removed = cur.rowcount or 0
                log_privacy_event(
                    conn, "RETENTION_PURGE", "Privacy Guard",
                    f"Executed retention purge for frames older than {days} days ({removed} rows purged).",
                    removed, True,
                )
                self._send_json({"ok": True, "purged_frames": removed, "cutoff": cutoff})
                return

        self._send_error("Endpoint not found", 404)

    # ---------- PATCH Routes ----------
    def _handle_patch_api(self, path: str, body: dict[str, Any]) -> None:
        with get_conn() as conn:
            m = re.fullmatch(r"/api/insights/(\d+)", path)
            if m:
                iid = int(m.group(1))
                status = str(body.get("status", "active"))
                if status not in ("active", "applied", "dismissed"):
                    raise ValueError("status must be active, applied, or dismissed")
                conn.execute("UPDATE insights SET status = ? WHERE id = ?", (status, iid))
                row = _row_to_dict(conn.execute("SELECT * FROM insights WHERE id = ?", (iid,)).fetchone())
                self._send_json({"insight": row})
                return
        self._send_error("Endpoint not found", 404)

    # ---------- DELETE Routes ----------
    def _handle_delete_api(self, path: str) -> None:
        with get_conn() as conn:
            m = re.fullmatch(r"/api/students/(\d+)", path)
            if m:
                sid = int(m.group(1))
                row = conn.execute("SELECT student_code FROM students WHERE id = ?", (sid,)).fetchone()
                if not row:
                    self._send_error("Student not found", 404)
                    return
                conn.execute("DELETE FROM students WHERE id = ?", (sid,))
                log_privacy_event(
                    conn, "DATA_ERASURE", "Administrator",
                    f"Erased anonymized student token for {row['student_code']} (Right-to-be-forgotten).",
                    1, True,
                )
                self._send_json({"ok": True, "deleted_id": sid})
                return
        self._send_error("Endpoint not found", 404)


def run_server(host: str = "127.0.0.1", port: int = 8080) -> None:
    init_db()
    server = ThreadingHTTPServer((host, port), ClassPulseHandler)
    print(f"ClassPulse AI offline server running at http://{host}:{port}")
    print(f"SQLite vault: {DB_PATH}")
    print("Privacy mode: ZERO RAW MEDIA STORED (local only)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down ClassPulse AI server.")
        server.server_close()


if __name__ == "__main__":
    port = int(os.environ.get("CLASSPULSE_PORT", "8080"))
    host = os.environ.get("CLASSPULSE_HOST", "127.0.0.1")
    run_server(host, port)
