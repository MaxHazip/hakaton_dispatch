"""Database enum constraints; values match the version 1 wire contract."""

from sqlalchemy import Enum


def db_enum(name: str, *values: str) -> Enum:
    return Enum(*values, name=name, native_enum=False, create_constraint=True, validate_strings=True)


ROLE = db_enum("role", "dispatcher", "supervisor")
CALL_STATUS = db_enum("call_status", "active", "completed", "cancelled")
CALL_SOURCE = db_enum("call_source", "dual_channel", "demo_replay", "manual")
SPEECH_STATUS = db_enum("speech_status", "open", "draining", "complete", "failed")
SPEAKER = db_enum("speaker", "caller", "dispatcher")
PRIORITY = db_enum("priority", "green", "yellow", "red")
ANALYSIS_STATUS = db_enum("analysis_status", "pending", "ready", "insufficient_data", "unavailable")
FACT_STATUS = db_enum("fact_status", "known", "unknown", "conflict")
FACT_SOURCE = db_enum("fact_source", "ai", "dispatcher")
STRESS_STATUS = db_enum("stress_status", "ready", "insufficient_data", "unavailable")
STRESS_ZONE = db_enum("stress_zone", "green", "yellow", "red", "unknown")
QUALITY = db_enum("quality", "good", "low", "unavailable")
ALERT_STATUS = db_enum("alert_status", "new", "acknowledged")
ALERT_KIND = db_enum("alert_kind", "department_overload")
