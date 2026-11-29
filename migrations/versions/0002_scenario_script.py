"""Add versioned scenario metadata and ordered script steps.

Revision ID: 0002_scenario_script
Revises: 0001_dispatch_models
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0002_scenario_script"
down_revision = "0001_dispatch_models"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("triage_assessments", sa.Column("scenario_id", sa.String(80), nullable=True))
    op.add_column("triage_assessments", sa.Column("scenario_version", sa.String(200), nullable=True))
    op.add_column("triage_assessments", sa.Column("script_steps", postgresql.JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False))
    op.create_check_constraint(op.f("ck_triage_assessments_scenario_script_pair"), "triage_assessments",
        "(scenario_id IS NULL) = (scenario_version IS NULL) AND (scenario_id IS NOT NULL OR script_steps = '[]'::jsonb)")


def downgrade():
    op.drop_constraint(op.f("ck_triage_assessments_scenario_script_pair"), "triage_assessments", type_="check")
    op.drop_column("triage_assessments", "script_steps")
    op.drop_column("triage_assessments", "scenario_version")
    op.drop_column("triage_assessments", "scenario_id")
