"""Privacy-preserving guardrails, hashing, redaction, and audit helpers."""

from __future__ import annotations

import hashlib
import os
import secrets
from datetime import datetime, timezone
from typing import Any

# Fields that must NEVER be persisted in the local database.
FORBIDDEN_MEDIA_KEYS = {
    "raw_frame",
    "image",
    "image_data",
    "image_base64",
    "video",
    "video_blob",
    "face_image",
    "photo",
    "raw_audio",
    "audio_blob",
    "audio_pcm",
    "audio_base64",
    "waveform_raw",
    "recording",
}

DEFAULT_PRIVACY_SETTINGS = {
    "edge_only_processing": "true",
    "store_raw_video": "false",
    "store_raw_audio": "false",
    "anonymized_hash_attendance": "true",
    "k_anonymity_min_group": "5",
    "retention_days": "30",
    "blur_mode_default": "pixelate",
    "auto_audit_enabled": "true",
}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def get_or_create_salt(salt_path: str) -> str:
    os.makedirs(os.path.dirname(salt_path), exist_ok=True)
    if os.path.exists(salt_path):
        with open(salt_path, "r", encoding="utf-8") as fh:
            salt = fh.read().strip()
            if salt:
                return salt
    salt = secrets.token_hex(32)
    with open(salt_path, "w", encoding="utf-8") as fh:
        fh.write(salt)
    return salt


def generate_anonymized_hash(student_code: str, course_id: int, salt: str) -> str:
    """Create a deterministic, salted SHA-256 embedding token (no raw biometric stored)."""
    material = f"{salt}|course:{course_id}|student:{student_code.strip().upper()}".encode("utf-8")
    digest = hashlib.sha256(material).hexdigest()
    return f"cp_hash_{digest[:20]}"


def sanitize_telemetry_payload(payload: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Strip any accidental raw media fields before database persistence."""
    redacted_keys: list[str] = []
    clean: dict[str, Any] = {}
    for key, value in payload.items():
        if key.lower() in FORBIDDEN_MEDIA_KEYS:
            redacted_keys.append(key)
            continue
        clean[key] = value
    return clean, redacted_keys


def apply_k_anonymity(zone_value: float, estimated_head_count: int, k_min: int) -> float:
    """Smooth zone-level scores when classroom count is below k-anonymity threshold."""
    if estimated_head_count <= 0:
        return 0.0
    if estimated_head_count < max(1, k_min):
        # Bucket to nearest 5 to prevent individual inference in tiny groups.
        return float(round(zone_value / 5.0) * 5)
    return round(float(zone_value), 1)
