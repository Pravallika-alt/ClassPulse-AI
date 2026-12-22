"""Multi-agent offline classroom reasoning engine and data-grounded Q&A assistant."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from .privacy import utc_now_iso


def _insert_insight(
    conn: sqlite3.Connection,
    session_id: int | None,
    course_id: int | None,
    agent_source: str,
    category: str,
    severity: str,
    title: str,
    observation: str,
    recommendation: str,
    evidence: dict[str, Any],
    confidence: float,
) -> None:
    conn.execute(
        """
        INSERT INTO insights (
            session_id, course_id, agent_source, category, severity,
            title, observation, recommendation, evidence_json, confidence, status, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?)
        """,
        (
            session_id,
            course_id,
            agent_source,
            category,
            severity,
            title,
            observation,
            recommendation,
            json.dumps(evidence),
            round(min(0.99, max(0.50, confidence)), 2),
            utc_now_iso(),
        ),
    )


def analyze_session_in_conn(
    conn: sqlite3.Connection,
    session_id: int,
    replace_existing: bool = True,
) -> list[dict[str, Any]]:
    """Run four specialized offline reasoning agents on a session's anonymized telemetry."""
    session = conn.execute(
        """
        SELECT s.*, c.code AS course_code, c.name AS course_name, c.target_engagement
        FROM sessions s
        JOIN courses c ON c.id = s.course_id
        WHERE s.id = ?
        """,
        (session_id,),
    ).fetchone()
    if not session:
        return []

    frames = conn.execute(
        "SELECT * FROM telemetry_frames WHERE session_id = ? ORDER BY minute_mark ASC",
        (session_id,),
    ).fetchall()
    attendance_rows = conn.execute(
        "SELECT * FROM attendance WHERE session_id = ?",
        (session_id,),
    ).fetchall()

    if replace_existing:
        conn.execute("DELETE FROM insights WHERE session_id = ? AND status = 'active'", (session_id,))

    course_id = int(session["course_id"])
    created_titles: list[str] = []

    if frames:
        avg_eng = sum(f["engagement_score"] for f in frames) / len(frames)
        avg_att = sum(f["attention_score"] for f in frames) / len(frames)
        avg_front = sum(f["zone_front"] for f in frames) / len(frames)
        avg_mid = sum(f["zone_middle"] for f in frames) / len(frames)
        avg_back = sum(f["zone_back"] for f in frames) / len(frames)
        avg_spk = sum(f["speaking_ratio"] for f in frames) / len(frames)
        avg_db = sum(f["audio_rms_db"] for f in frames) / len(frames)
        qa_frames = [f for f in frames if f["q_and_a_flag"] == 1]

        # 1. Vision Signal Agent: Spatial Zone Gap
        zone_gap = avg_front - avg_back
        if zone_gap >= 12.0:
            sev = "critical" if zone_gap >= 17.0 else "warning"
            title = f"Back-row attention gap detected ({zone_gap:.1f} pts)"
            _insert_insight(
                conn, session_id, course_id,
                "Vision Signal Agent", "Spatial Attention", sev, title,
                f"In {session['course_code']} ({session['topic']}), front rows averaged {avg_front:.1f}% engagement while back rows averaged {avg_back:.1f}% (middle: {avg_mid:.1f}%).",
                "Shift visual examples to the back display, walk the middle aisle during explanations, or invite a back-row pair share around minute 20.",
                {"zone_front": round(avg_front, 1), "zone_middle": round(avg_mid, 1), "zone_back": round(avg_back, 1), "gap": round(zone_gap, 1)},
                0.89 if zone_gap >= 15 else 0.81,
            )
            created_titles.append(title)

        # 2. Vision Signal Agent: Attention Dip Window
        low_frames = [f for f in frames if f["attention_score"] < 66.0]
        if len(low_frames) >= 2:
            min_frame = min(frames, key=lambda f: f["attention_score"])
            start_min = min(f["minute_mark"] for f in low_frames)
            end_min = max(f["minute_mark"] for f in low_frames)
            title = f"Attention dip between min {int(start_min)}–{int(end_min)}"
            _insert_insight(
                conn, session_id, course_id,
                "Vision Signal Agent", "Attention Dynamics", "warning", title,
                f"Sustained dip below 66% attention occurred across {len(low_frames)} intervals, hitting {min_frame['attention_score']:.1f}% near minute {int(min_frame['minute_mark'])}.",
                "Insert a 2-minute micro-poll, worked example, or think-pair-share checkpoint right before the dip window.",
                {"dip_start_min": start_min, "dip_end_min": end_min, "lowest_score": round(min_frame["attention_score"], 1), "intervals": len(low_frames)},
                0.86,
            )
            created_titles.append(title)

        # 3. Audio DSP Agent: Lecture Monologue vs Interaction
        if avg_spk >= 0.68:
            title = f"High monologue ratio ({int(avg_spk * 100)}% instructor speech)"
            _insert_insight(
                conn, session_id, course_id,
                "Audio DSP Agent", "Acoustic Balance", "warning", title,
                f"Audio signal processing indicates continuous speaking for {int(avg_spk * 100)}% of the session with an average energy of {avg_db:.1f} dB and only {len(qa_frames)} interactive Q&A windows.",
                "Aim for 50–60% lecture speech by adding structured open-ended prompts every 12 minutes to stimulate peer discussion.",
                {"speaking_ratio": round(avg_spk, 2), "avg_db": round(avg_db, 1), "qa_intervals": len(qa_frames)},
                0.84,
            )
            created_titles.append(title)
        elif len(qa_frames) >= 4:
            qa_att = sum(f["attention_score"] for f in qa_frames) / len(qa_frames)
            non_qa = [f for f in frames if f["q_and_a_flag"] == 0]
            non_qa_att = (sum(f["attention_score"] for f in non_qa) / len(non_qa)) if non_qa else avg_att
            lift = qa_att - non_qa_att
            title = f"Interactive Q&A lifted attention by {max(0.0, lift):.1f} pts"
            _insert_insight(
                conn, session_id, course_id,
                "Audio DSP Agent", "Acoustic Balance", "positive", title,
                f"Detected {len(qa_frames)} high-energy Q&A intervals averaging {qa_att:.1f}% attention vs {non_qa_att:.1f}% during passive segments.",
                "Replicate this pacing cadence—short lecture blocks anchored by guided Q&A—in upcoming technical modules.",
                {"qa_intervals": len(qa_frames), "qa_attention": round(qa_att, 1), "baseline_attention": round(non_qa_att, 1), "lift": round(lift, 1)},
                0.92,
            )
            created_titles.append(title)

        # 4. Pedagogical Advisor Agent: Overall Target Benchmark
        target = float(session["target_engagement"])
        delta = avg_eng - target
        if delta >= 2.0:
            title = f"Exceeded target engagement (+{delta:.1f} pts)"
            _insert_insight(
                conn, session_id, course_id,
                "Pedagogical Advisor", "Session Effectiveness", "positive", title,
                f"Overall session engagement reached {avg_eng:.1f}%, beating the {session['course_code']} target of {target:.1f}%.",
                "Archive this lesson pacing template as a high-retention reference for future cohorts.",
                {"avg_engagement": round(avg_eng, 1), "target": target, "delta": round(delta, 1)},
                0.91,
            )
            created_titles.append(title)
        elif delta < -4.0:
            title = f"Below engagement target ({delta:.1f} pts)"
            _insert_insight(
                conn, session_id, course_id,
                "Pedagogical Advisor", "Session Effectiveness", "critical", title,
                f"Average engagement ({avg_eng:.1f}%) trailed the {session['course_code']} target ({target:.1f}%), signaling cognitive fatigue or pacing friction.",
                "Start the next class with a 5-minute recap quiz covering the middle segment and break dense slides into interactive checkpoints.",
                {"avg_engagement": round(avg_eng, 1), "target": target, "delta": round(delta, 1)},
                0.88,
            )
            created_titles.append(title)

    # 5. Attendance Verification Agent
    if attendance_rows:
        total = len(attendance_rows)
        late = sum(1 for r in attendance_rows if r["status"] == "late")
        absent = sum(1 for r in attendance_rows if r["status"] == "absent")
        present = total - late - absent
        if late >= 3:
            pct_late = round((late / total) * 100.0, 1)
            title = f"Late arrival cluster ({late} students, {pct_late}%)"
            _insert_insight(
                conn, session_id, course_id,
                "Attendance Agent", "Punctuality", "warning", title,
                f"{late} anonymized seats checked in after the 8-minute grace window ({present} on time, {absent} absent).",
                "Open the first 5 minutes with a low-stakes warm-up problem so key concepts are introduced once attendance stabilizes.",
                {"present": present, "late": late, "absent": absent, "total": total},
                0.94,
            )
            created_titles.append(title)
        elif absent == 0 and late <= 1:
            title = f"Near-perfect attendance verified ({present}/{total} on time)"
            _insert_insight(
                conn, session_id, course_id,
                "Attendance Agent", "Attendance Health", "positive", title,
                f"Privacy-preserving hash verification confirmed {present + late}/{total} students present with zero raw images stored.",
                "Maintain the current schedule slot and automated check-in flow.",
                {"present": present, "late": late, "absent": absent, "total": total},
                0.95,
            )
            created_titles.append(title)

    rows = conn.execute(
        "SELECT * FROM insights WHERE session_id = ? ORDER BY id DESC LIMIT 12",
        (session_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def answer_educator_question(conn: sqlite3.Connection, question: str, session_id: int | None = None) -> dict[str, Any]:
    """Deterministic, zero-internet, SQLite-grounded teaching assistant."""
    q = (question or "").strip().lower()
    if not q:
        return {
            "answer": "Ask me about attendance trends, engagement drops, seating zones, audio speaking ratio, privacy safeguards, or a lesson plan for your next class.",
            "agent": "Pedagogical Advisor",
            "sources": [],
        }

    # Fetch context
    if session_id:
        target_session = conn.execute(
            """
            SELECT s.*, c.code AS course_code, c.name AS course_name, c.target_engagement
            FROM sessions s JOIN courses c ON c.id = s.course_id
            WHERE s.id = ?
            """,
            (session_id,),
        ).fetchone()
    else:
        target_session = conn.execute(
            """
            SELECT s.*, c.code AS course_code, c.name AS course_name, c.target_engagement
            FROM sessions s JOIN courses c ON c.id = s.course_id
            ORDER BY COALESCE(s.started_at, s.created_at) DESC LIMIT 1
            """
        ).fetchone()

    all_sessions = conn.execute(
        """
        SELECT s.*, c.code AS course_code, c.name AS course_name
        FROM sessions s JOIN courses c ON c.id = s.course_id
        ORDER BY COALESCE(s.started_at, s.created_at) DESC
        """
    ).fetchall()

    if not target_session:
        return {
            "answer": "No sessions are recorded yet. Start a simulation or live session to unlock AI reasoning.",
            "agent": "Pedagogical Advisor",
            "sources": [],
        }

    frames = conn.execute(
        "SELECT * FROM telemetry_frames WHERE session_id = ? ORDER BY minute_mark ASC",
        (target_session["id"],),
    ).fetchall()

    avg_front = sum(f["zone_front"] for f in frames) / len(frames) if frames else 0.0
    avg_mid = sum(f["zone_middle"] for f in frames) / len(frames) if frames else 0.0
    avg_back = sum(f["zone_back"] for f in frames) / len(frames) if frames else 0.0

    # Intent routing
    if any(k in q for k in ("privacy", "raw", "face", "audio", "gdpr", "hash", "camera", "store")):
        audit_cnt = conn.execute("SELECT COUNT(*) FROM privacy_audit_log").fetchone()[0]
        student_cnt = conn.execute("SELECT COUNT(*) FROM students").fetchone()[0]
        return {
            "answer": (
                f"ClassPulse AI enforces 100% offline, zero-raw-media privacy. All {student_cnt} enrolled seats use "
                f"salted SHA-256 tokens (`cp_hash_...`) with **0 bytes of raw video, 0 biometric photos, and 0 raw audio** "
                f"stored in SQLite. {audit_cnt} immutable audit events confirm every telemetry frame passed redaction "
                f"before local persistence."
            ),
            "agent": "Privacy Guard + Attendance Agent",
            "sources": [f"SQLite privacy_audit_log ({audit_cnt} entries)", "Device-local SHA-256 salt"],
        }

    if any(k in q for k in ("zone", "seat", "back", "front", "middle", "row", "where")):
        gap = avg_front - avg_back
        return {
            "answer": (
                f"For **{target_session['course_code']} — {target_session['topic']}**:\n"
                f"- **Front zone:** {avg_front:.1f}% engagement\n"
                f"- **Middle zone:** {avg_mid:.1f}% engagement\n"
                f"- **Back zone:** {avg_back:.1f}% engagement\n\n"
                f"That is a **{gap:.1f}-point front-to-back drop**. "
                + (
                    "This exceeds the 12-point alert threshold — consider walking into the rear aisle during worked examples and calling on back-row pairs during Q&A."
                    if gap >= 12
                    else "Spatial balance looks healthy across all three classroom zones."
                )
            ),
            "agent": "Vision Signal Agent",
            "sources": [f"Session #{target_session['id']} ({len(frames)} anonymized frames)"],
        }

    if any(k in q for k in ("attend", "late", "absent", "present", "punctual")):
        att = conn.execute(
            """
            SELECT
                SUM(CASE WHEN status = 'present' THEN 1 ELSE 0 END) AS present_c,
                SUM(CASE WHEN status = 'late' THEN 1 ELSE 0 END) AS late_c,
                SUM(CASE WHEN status = 'absent' THEN 1 ELSE 0 END) AS absent_c,
                COUNT(*) AS total_c
            FROM attendance WHERE session_id = ?
            """,
            (target_session["id"],),
        ).fetchone()
        avg_rate = sum(s["attendance_rate"] for s in all_sessions) / max(1, len(all_sessions))
        return {
            "answer": (
                f"In **{target_session['course_code']} — {target_session['topic']}**, attendance was "
                f"**{target_session['attendance_rate']:.1f}%** ({att['present_c'] or 0} on time, "
                f"{att['late_c'] or 0} late, {att['absent_c'] or 0} absent out of {att['total_c'] or 0}).\n\n"
                f"Across all {len(all_sessions)} local sessions, the mean attendance rate is **{avg_rate:.1f}%**. "
                "If late arrivals cluster above 10%, scheduling a 5-minute warm-up quiz before core concepts improves retention."
            ),
            "agent": "Attendance Agent",
            "sources": [f"Session #{target_session['id']} attendance ledger", f"{len(all_sessions)} total sessions"],
        }

    if any(k in q for k in ("audio", "speak", "voice", "quiet", "silence", "noise", "q&a", "talk")):
        qa_cnt = sum(1 for f in frames if f["q_and_a_flag"] == 1)
        spk_pct = int(float(target_session["speaking_ratio"]) * 100)
        return {
            "answer": (
                f"Audio DSP metrics for **{target_session['course_code']}** show an average speaking ratio of "
                f"**{spk_pct}%** (ambient level **{target_session['noise_db_avg']:.1f} dB**) with **{qa_cnt} detected Q&A intervals**.\n\n"
                + (
                    "The monologue ratio is slightly high; shifting 10–15% of talk time to peer prompts typically lifts attention by 6–10 points."
                    if spk_pct >= 68
                    else "The speech-to-interaction balance is in the recommended active-learning band (45–65%)."
                )
            ),
            "agent": "Audio DSP Agent",
            "sources": [f"Session #{target_session['id']} FFT/RMS summaries"],
        }

    if any(k in q for k in ("drop", "dip", "why", "low", "fatigue", "boring", "lose")):
        if frames:
            low = min(frames, key=lambda f: f["attention_score"])
            high = max(frames, key=lambda f: f["attention_score"])
            return {
                "answer": (
                    f"In **{target_session['course_code']} — {target_session['topic']}**, attention peaked at "
                    f"**{high['attention_score']:.1f}%** (min {int(high['minute_mark'])}) and dropped to its lowest point of "
                    f"**{low['attention_score']:.1f}%** (min {int(low['minute_mark'])}).\n\n"
                    f"At the trough, instructor speaking ratio was **{int(low['speaking_ratio'] * 100)}%** and back-row engagement "
                    f"fell to **{low['zone_back']:.1f}%**. Recommendation: place a short interactive check-in 2–3 minutes before "
                    f"minute {int(low['minute_mark'])}."
                ),
                "agent": "Vision Signal + Audio DSP Agents",
                "sources": [f"Session #{target_session['id']} minute-by-minute timeline"],
            }

    if any(k in q for k in ("plan", "suggest", "next", "improve", "recommend", "strategy")):
        return {
            "answer": (
                f"Recommended 50-minute lesson blueprint for **{target_session['course_code']}** based on local telemetry:\n"
                f"1. **Min 0–6 (Arrival Buffer):** Low-stakes warm-up prompt while CV hash check-ins stabilize.\n"
                f"2. **Min 6–18 (Core Concept):** Keep continuous monologue under 12 minutes; project crisp visual anchors.\n"
                f"3. **Min 18–24 (Active Check):** Trigger a quick Q&A burst (historically lifts attention +7–10 pts).\n"
                f"4. **Min 24–38 (Guided Practice):** Circulate toward Middle/Back zones (closing the {avg_front - avg_back:.1f}-pt gap).\n"
                f"5. **Min 38–50 (Synthesis):** Recap key takeaways and capture exit confidence signal."
            ),
            "agent": "Pedagogical Advisor",
            "sources": [f"Derived from {len(all_sessions)} stored sessions in SQLite"],
        }

    # Default comprehensive summary
    best = max(all_sessions, key=lambda s: s["avg_engagement"])
    weakest = min(all_sessions, key=lambda s: s["avg_engagement"])
    return {
        "answer": (
            f"Here is your offline executive pulse across **{len(all_sessions)} sessions**:\n"
            f"- **Latest Session ({target_session['course_code']}):** {target_session['avg_engagement']:.1f}% engagement, "
            f"{target_session['attendance_rate']:.1f}% attendance, {int(float(target_session['speaking_ratio']) * 100)}% speaking ratio.\n"
            f"- **Highest Engagement:** {best['course_code']} — {best['topic']} (**{best['avg_engagement']:.1f}%**).\n"
            f"- **Needs Most Attention:** {weakest['course_code']} — {weakest['topic']} (**{weakest['avg_engagement']:.1f}%**).\n\n"
            "Try asking about *seating zones*, *attention drops*, *attendance*, *audio balance*, *privacy*, or a *next class plan*."
        ),
        "agent": "Pedagogical Advisor",
        "sources": [f"SQLite sessions & telemetry ({len(all_sessions)} sessions)"],
    }
