import os
import subprocess
import sys
from pathlib import Path
from typing import get_args

from sqlalchemy.dialects.postgresql import dialect
from sqlalchemy.orm import configure_mappers
from sqlalchemy.schema import CreateIndex, CreateTable

from backend.app import models
from backend.app.schemas import models as dto

ROOT = Path(__file__).resolve().parents[2]
EXPECTED_TABLES = {
    "departments", "users", "shifts", "calls", "transcript_segments", "call_facts",
    "triage_assessments", "triage_decisions", "call_cards", "stress_assessments",
    "department_aggregates", "alerts", "audit_logs", "knowledge_documents",
    "knowledge_chunks", "knowledge_embeddings",
}


def test_all_models_registered_and_compile():
    configure_mappers()
    assert set(models.Base.metadata.tables) == EXPECTED_TABLES
    for table in models.Base.metadata.sorted_tables:
        assert str(CreateTable(table).compile(dialect=dialect()))
        for index in table.indexes:
            assert str(CreateIndex(index).compile(dialect=dialect()))


def test_wire_enum_values_match():
    pairs = [
        (models.User.role, dto.Role), (models.Call.status, dto.CallStatus),
        (models.Call.source, dto.Source), (models.Call.speech_status, dto.SpeechStatus),
        (models.TranscriptSegment.speaker, dto.Speaker),
        (models.TriageAssessment.status, dto.AnalysisStatus),
        (models.TriageDecision.priority, dto.Priority), (models.StressAssessment.zone, dto.Zone),
    ]
    for column, wire_type in pairs:
        assert set(column.type.enums) == set(get_args(wire_type))


def test_one_active_shift_and_call_constraints():
    for model, name, predicate in [
        (models.Shift, "uq_shifts_active_dispatcher", "ended_at IS NULL"),
        (models.Call, "uq_calls_active_dispatcher", "status = 'active'"),
    ]:
        index = next(i for i in model.__table__.indexes if i.name == name)
        sql = str(CreateIndex(index).compile(dialect=dialect()))
        assert index.unique and f"WHERE {predicate}" in sql


def test_initial_migration_offline():
    env = os.environ | {
        "DATABASE_URL": "postgresql+asyncpg://test:test@127.0.0.1:5432/test",
        "SECRET_KEY": "unit-test-only-not-for-production-1234", "ACCESS_TOKEN_EXPIRE_MINUTES": "60",
    }
    result = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head", "--sql"],
                            cwd=ROOT, env=env, capture_output=True, text=True, check=True)
    sql = result.stdout
    assert "CREATE EXTENSION IF NOT EXISTS vector" in sql
    for table in EXPECTED_TABLES:
        assert f"CREATE TABLE {table} (" in sql
    assert sql.index("CREATE EXTENSION") < sql.index("CREATE TABLE knowledge_embeddings")
    assert "ALTER TABLE triage_assessments ADD COLUMN scenario_id" in sql
    assert "ALTER TABLE triage_assessments ADD COLUMN script_steps" in sql
    result = subprocess.run([sys.executable, "-m", "alembic", "downgrade", "0002_scenario_script:base", "--sql"],
                            cwd=ROOT, env=env, capture_output=True, text=True, check=True)
    for table in EXPECTED_TABLES:
        assert f"DROP TABLE {table};" in result.stdout
