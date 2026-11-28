"""Initial dispatch ORM schema and pgvector extension.

Revision ID: 0001_dispatch_models
Revises:
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from pgvector.sqlalchemy import VECTOR

revision = "0001_dispatch_models"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table('departments',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('dashboard_revision', sa.Integer(), server_default=sa.text('0'), nullable=False),
    sa.CheckConstraint('dashboard_revision >= 0', name=op.f('ck_departments_dashboard_revision_nonnegative')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_departments')),
    sa.UniqueConstraint('name', name=op.f('uq_departments_name'))
    )
    op.create_table('knowledge_documents',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('title', sa.Text(), nullable=False),
    sa.Column('source_url', sa.Text(), nullable=False),
    sa.Column('version', sa.String(length=200), nullable=False),
    sa.Column('imported_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_knowledge_documents')),
    sa.UniqueConstraint('source_url', 'version', name='uq_knowledge_documents_source_version')
    )
    op.create_table('department_aggregates',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('department_id', sa.Uuid(), nullable=False),
    sa.Column('measured_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('active_dispatchers', sa.Integer(), nullable=False),
    sa.Column('calls_this_shift_total', sa.Integer(), nullable=False),
    sa.Column('green_count', sa.Integer(), nullable=True),
    sa.Column('yellow_count', sa.Integer(), nullable=True),
    sa.Column('red_count', sa.Integer(), nullable=True),
    sa.Column('unknown_count', sa.Integer(), nullable=True),
    sa.Column('mean_score', sa.Float(), nullable=True),
    sa.Column('suppressed', sa.Boolean(), nullable=False),
    sa.CheckConstraint('(suppressed AND green_count IS NULL AND yellow_count IS NULL AND red_count IS NULL AND unknown_count IS NULL AND mean_score IS NULL) OR (NOT suppressed AND green_count IS NOT NULL AND yellow_count IS NOT NULL AND red_count IS NOT NULL AND unknown_count IS NOT NULL AND green_count >= 0 AND yellow_count >= 0 AND red_count >= 0 AND unknown_count >= 0 AND green_count + yellow_count + red_count + unknown_count = active_dispatchers)', name=op.f('ck_department_aggregates_privacy_counts')),
    sa.CheckConstraint('active_dispatchers >= 0 AND calls_this_shift_total >= 0', name=op.f('ck_department_aggregates_counts_nonnegative')),
    sa.CheckConstraint('mean_score IS NULL OR mean_score BETWEEN 0 AND 100', name=op.f('ck_department_aggregates_mean_score_range')),
    sa.CheckConstraint('suppressed OR active_dispatchers >= 5', name=op.f('ck_department_aggregates_minimum_group')),
    sa.ForeignKeyConstraint(['department_id'], ['departments.id'], name=op.f('fk_department_aggregates_department_id_departments')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_department_aggregates')),
    sa.UniqueConstraint('department_id', 'measured_at', name='uq_department_aggregates_department_time')
    )
    op.create_table('knowledge_chunks',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('document_id', sa.Uuid(), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('content', sa.Text(), nullable=False),
    sa.Column('section', sa.Text(), nullable=True),
    sa.CheckConstraint('position >= 0 AND length(content) > 0', name=op.f('ck_knowledge_chunks_valid_chunk')),
    sa.ForeignKeyConstraint(['document_id'], ['knowledge_documents.id'], name=op.f('fk_knowledge_chunks_document_id_knowledge_documents')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_knowledge_chunks')),
    sa.UniqueConstraint('document_id', 'position', name='uq_knowledge_chunks_document_position')
    )
    op.create_table('users',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('department_id', sa.Uuid(), nullable=False),
    sa.Column('login', sa.String(length=100), nullable=False),
    sa.Column('display_name', sa.String(length=200), nullable=False),
    sa.Column('password_hash', sa.Text(), nullable=False),
    sa.Column('role', sa.Enum('dispatcher', 'supervisor', name='role', native_enum=False, create_constraint=True), nullable=False),
    sa.Column('is_active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
    sa.Column('stress_revision', sa.Integer(), server_default=sa.text('0'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('stress_revision >= 0', name=op.f('ck_users_stress_revision_nonnegative')),
    sa.ForeignKeyConstraint(['department_id'], ['departments.id'], name=op.f('fk_users_department_id_departments')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_users')),
    sa.UniqueConstraint('login', name=op.f('uq_users_login'))
    )
    op.create_index(op.f('ix_users_department_id'), 'users', ['department_id'], unique=False)
    op.create_table('alerts',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('department_id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('episode_started_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('status', sa.Enum('new', 'acknowledged', name='alert_status', native_enum=False, create_constraint=True), server_default='new', nullable=False),
    sa.Column('kind', sa.Enum('department_overload', name='alert_kind', native_enum=False, create_constraint=True), server_default='department_overload', nullable=False),
    sa.Column('message', sa.Text(), nullable=False),
    sa.Column('acknowledged_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('acknowledged_by', sa.Uuid(), nullable=True),
    sa.CheckConstraint("(status = 'acknowledged') = (acknowledged_at IS NOT NULL)", name=op.f('ck_alerts_ack_status')),
    sa.CheckConstraint('(acknowledged_at IS NULL) = (acknowledged_by IS NULL)', name=op.f('ck_alerts_ack_actor')),
    sa.CheckConstraint('acknowledged_at IS NULL OR acknowledged_at >= created_at', name=op.f('ck_alerts_ack_time')),
    sa.ForeignKeyConstraint(['acknowledged_by'], ['users.id'], name=op.f('fk_alerts_acknowledged_by_users')),
    sa.ForeignKeyConstraint(['department_id'], ['departments.id'], name=op.f('fk_alerts_department_id_departments')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_alerts')),
    sa.UniqueConstraint('department_id', 'kind', 'episode_started_at', name='uq_alerts_department_episode')
    )
    op.create_index('ix_alerts_department_created', 'alerts', ['department_id', 'created_at'], unique=False)
    op.create_table('knowledge_embeddings',
    sa.Column('chunk_id', sa.Uuid(), nullable=False),
    sa.Column('model_name', sa.String(length=200), nullable=False),
    sa.Column('dimensions', sa.Integer(), nullable=False),
    sa.Column('embedding', VECTOR(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('dimensions > 0 AND vector_dims(embedding) = dimensions', name=op.f('ck_knowledge_embeddings_dimension_match')),
    sa.ForeignKeyConstraint(['chunk_id'], ['knowledge_chunks.id'], name=op.f('fk_knowledge_embeddings_chunk_id_knowledge_chunks')),
    sa.PrimaryKeyConstraint('chunk_id', 'model_name', 'dimensions', name=op.f('pk_knowledge_embeddings'))
    )
    op.create_index('ix_knowledge_embeddings_model_dimensions', 'knowledge_embeddings', ['model_name', 'dimensions'], unique=False)
    op.create_table('shifts',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('dispatcher_id', sa.Uuid(), nullable=False),
    sa.Column('started_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('ended_at', sa.DateTime(timezone=True), nullable=True),
    sa.CheckConstraint('ended_at IS NULL OR ended_at >= started_at', name=op.f('ck_shifts_time_order')),
    sa.ForeignKeyConstraint(['dispatcher_id'], ['users.id'], name=op.f('fk_shifts_dispatcher_id_users')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_shifts')),
    sa.UniqueConstraint('id', 'dispatcher_id', name='uq_shifts_id_dispatcher')
    )
    op.create_index('ix_shifts_dispatcher_started', 'shifts', ['dispatcher_id', 'started_at'], unique=False)
    op.create_index('uq_shifts_active_dispatcher', 'shifts', ['dispatcher_id'], unique=True, postgresql_where=sa.text('ended_at IS NULL'))
    op.create_table('calls',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('shift_id', sa.Uuid(), nullable=False),
    sa.Column('dispatcher_id', sa.Uuid(), nullable=False),
    sa.Column('status', sa.Enum('active', 'completed', 'cancelled', name='call_status', native_enum=False, create_constraint=True), server_default='active', nullable=False),
    sa.Column('source', sa.Enum('dual_channel', 'demo_replay', 'manual', name='call_source', native_enum=False, create_constraint=True), server_default='demo_replay', nullable=False),
    sa.Column('speech_status', sa.Enum('open', 'draining', 'complete', 'failed', name='speech_status', native_enum=False, create_constraint=True), server_default='open', nullable=False),
    sa.Column('started_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('ended_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('callback_phone', sa.String(length=32), nullable=True),
    sa.Column('location', sa.String(length=500), nullable=True),
    sa.Column('revision', sa.Integer(), server_default=sa.text('0'), nullable=False),
    sa.Column('transcript_revision', sa.Integer(), server_default=sa.text('0'), nullable=False),
    sa.Column('analysis_revision', sa.Integer(), server_default=sa.text('0'), nullable=False),
    sa.Column('analysis_input_revision', sa.Integer(), server_default=sa.text('0'), nullable=False),
    sa.Column('analyzed_transcript_revision', sa.Integer(), nullable=True),
    sa.Column('analyzed_input_revision', sa.Integer(), nullable=True),
    sa.CheckConstraint("(status = 'active') = (ended_at IS NULL)", name=op.f('ck_calls_status_end_time')),
    sa.CheckConstraint('analyzed_input_revision IS NULL OR analyzed_input_revision BETWEEN 0 AND analysis_input_revision', name=op.f('ck_calls_analyzed_input_revision')),
    sa.CheckConstraint('analyzed_transcript_revision IS NULL OR analyzed_transcript_revision BETWEEN 0 AND transcript_revision', name=op.f('ck_calls_analyzed_transcript_revision')),
    sa.CheckConstraint('ended_at IS NULL OR ended_at >= started_at', name=op.f('ck_calls_time_order')),
    sa.CheckConstraint('revision >= 0 AND transcript_revision >= 0 AND analysis_revision >= 0 AND analysis_input_revision >= 0', name=op.f('ck_calls_revisions_nonnegative')),
    sa.ForeignKeyConstraint(['shift_id', 'dispatcher_id'], ['shifts.id', 'shifts.dispatcher_id'], name='fk_calls_shift_dispatcher'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_calls'))
    )
    op.create_index('ix_calls_dispatcher_started', 'calls', ['dispatcher_id', 'started_at', 'id'], unique=False)
    op.create_index('ix_calls_shift_started', 'calls', ['shift_id', 'started_at'], unique=False)
    op.create_index('uq_calls_active_dispatcher', 'calls', ['dispatcher_id'], unique=True, postgresql_where=sa.text("status = 'active'"))
    op.create_table('stress_assessments',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('shift_id', sa.Uuid(), nullable=False),
    sa.Column('dispatcher_id', sa.Uuid(), nullable=False),
    sa.Column('measured_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('revision', sa.Integer(), nullable=False),
    sa.Column('status', sa.Enum('ready', 'insufficient_data', 'unavailable', name='stress_status', native_enum=False, create_constraint=True), nullable=False),
    sa.Column('score', sa.Float(), nullable=True),
    sa.Column('zone', sa.Enum('green', 'yellow', 'red', 'unknown', name='stress_zone', native_enum=False, create_constraint=True), nullable=False),
    sa.Column('factors', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False),
    sa.Column('method_version', sa.Text(), nullable=False),
    sa.Column('quality', sa.Enum('good', 'low', 'unavailable', name='quality', native_enum=False, create_constraint=True), nullable=False),
    sa.CheckConstraint("(status = 'ready' AND score IS NOT NULL AND zone <> 'unknown') OR (status <> 'ready' AND score IS NULL AND zone = 'unknown')", name=op.f('ck_stress_assessments_score_status')),
    sa.CheckConstraint('revision > 0', name=op.f('ck_stress_assessments_revision_positive')),
    sa.CheckConstraint('score IS NULL OR score BETWEEN 0 AND 100', name=op.f('ck_stress_assessments_score_range')),
    sa.ForeignKeyConstraint(['shift_id', 'dispatcher_id'], ['shifts.id', 'shifts.dispatcher_id'], name='fk_stress_assessments_shift_dispatcher'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_stress_assessments')),
    sa.UniqueConstraint('dispatcher_id', 'revision', name='uq_stress_assessments_dispatcher_revision'),
    sa.UniqueConstraint('shift_id', 'measured_at', name='uq_stress_assessments_shift_time')
    )
    op.create_table('audit_logs',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('actor_id', sa.Uuid(), nullable=True),
    sa.Column('call_id', sa.Uuid(), nullable=True),
    sa.Column('department_id', sa.Uuid(), nullable=True),
    sa.Column('action', sa.String(length=80), nullable=False),
    sa.Column('target_id', sa.Uuid(), nullable=True),
    sa.Column('fact_code', sa.String(length=80), nullable=True),
    sa.Column('reason', sa.String(length=500), nullable=True),
    sa.Column('revision_before', sa.Integer(), nullable=True),
    sa.Column('revision_after', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('revision_after IS NULL OR revision_after >= 0', name=op.f('ck_audit_logs_after_nonnegative')),
    sa.CheckConstraint('revision_before IS NULL OR revision_before >= 0', name=op.f('ck_audit_logs_before_nonnegative')),
    sa.ForeignKeyConstraint(['actor_id'], ['users.id'], name=op.f('fk_audit_logs_actor_id_users')),
    sa.ForeignKeyConstraint(['call_id'], ['calls.id'], name=op.f('fk_audit_logs_call_id_calls')),
    sa.ForeignKeyConstraint(['department_id'], ['departments.id'], name=op.f('fk_audit_logs_department_id_departments')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_audit_logs'))
    )
    op.create_index('ix_audit_logs_actor_created', 'audit_logs', ['actor_id', 'created_at'], unique=False)
    op.create_index('ix_audit_logs_call_created', 'audit_logs', ['call_id', 'created_at'], unique=False)
    op.create_table('call_cards',
    sa.Column('call_id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('snapshot', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.ForeignKeyConstraint(['call_id'], ['calls.id'], name=op.f('fk_call_cards_call_id_calls')),
    sa.PrimaryKeyConstraint('call_id', name=op.f('pk_call_cards'))
    )
    op.create_table('call_facts',
    sa.Column('call_id', sa.Uuid(), nullable=False),
    sa.Column('code', sa.String(length=80), nullable=False),
    sa.Column('status', sa.Enum('known', 'unknown', 'conflict', name='fact_status', native_enum=False, create_constraint=True), nullable=False),
    sa.Column('value', postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=True),
    sa.Column('unit', sa.Text(), nullable=True),
    sa.Column('source', sa.Enum('ai', 'dispatcher', name='fact_source', native_enum=False, create_constraint=True), nullable=False),
    sa.Column('evidence_segment_ids', postgresql.ARRAY(postgresql.UUID()), server_default=sa.text("'{}'::uuid[]"), nullable=False),
    sa.CheckConstraint("(status = 'known') = (value IS NOT NULL) AND (value IS NULL OR jsonb_typeof(value) <> 'null')", name=op.f('ck_call_facts_known_value')),
    sa.CheckConstraint("code ~ '^[a-z][a-z0-9_]*$'", name=op.f('ck_call_facts_code_format')),
    sa.CheckConstraint("source <> 'ai' OR status <> 'known' OR cardinality(evidence_segment_ids) > 0", name=op.f('ck_call_facts_ai_evidence')),
    sa.ForeignKeyConstraint(['call_id'], ['calls.id'], name=op.f('fk_call_facts_call_id_calls')),
    sa.PrimaryKeyConstraint('call_id', 'code', name=op.f('pk_call_facts'))
    )
    op.create_table('transcript_segments',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('call_id', sa.Uuid(), nullable=False),
    sa.Column('speaker', sa.Enum('caller', 'dispatcher', name='speaker', native_enum=False, create_constraint=True), nullable=False),
    sa.Column('text', sa.String(length=4000), nullable=False),
    sa.Column('start_ms', sa.Integer(), nullable=False),
    sa.Column('end_ms', sa.Integer(), nullable=False),
    sa.Column('confidence', sa.Float(), nullable=True),
    sa.CheckConstraint('confidence IS NULL OR confidence BETWEEN 0 AND 1', name=op.f('ck_transcript_segments_confidence_range')),
    sa.CheckConstraint('length(text) > 0', name=op.f('ck_transcript_segments_nonempty_text')),
    sa.CheckConstraint('start_ms >= 0 AND end_ms > start_ms', name=op.f('ck_transcript_segments_valid_interval')),
    sa.ForeignKeyConstraint(['call_id'], ['calls.id'], name=op.f('fk_transcript_segments_call_id_calls')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_transcript_segments'))
    )
    op.create_index('ix_transcript_segments_call_start', 'transcript_segments', ['call_id', 'start_ms', 'id'], unique=False)
    op.create_table('triage_assessments',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('call_id', sa.Uuid(), nullable=False),
    sa.Column('revision', sa.Integer(), nullable=False),
    sa.Column('based_on_transcript_revision', sa.Integer(), nullable=False),
    sa.Column('based_on_input_revision', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('status', sa.Enum('pending', 'ready', 'insufficient_data', 'unavailable', name='analysis_status', native_enum=False, create_constraint=True), nullable=False),
    sa.Column('priority', sa.Enum('green', 'yellow', 'red', name='priority', native_enum=False, create_constraint=True), nullable=True),
    sa.Column('protocol_version', sa.Text(), nullable=True),
    sa.Column('reasons', postgresql.ARRAY(sa.Text()), server_default=sa.text("'{}'::text[]"), nullable=False),
    sa.Column('evidence_segment_ids', postgresql.ARRAY(postgresql.UUID()), server_default=sa.text("'{}'::uuid[]"), nullable=False),
    sa.Column('questions', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False),
    sa.CheckConstraint("priority IS NULL OR (status = 'ready' AND protocol_version IS NOT NULL AND length(protocol_version) > 0 AND cardinality(reasons) > 0 AND cardinality(evidence_segment_ids) > 0)", name=op.f('ck_triage_assessments_priority_evidence')),
    sa.CheckConstraint('revision >= 0 AND based_on_transcript_revision >= 0 AND based_on_input_revision >= 0', name=op.f('ck_triage_assessments_revisions_nonnegative')),
    sa.ForeignKeyConstraint(['call_id'], ['calls.id'], name=op.f('fk_triage_assessments_call_id_calls')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_triage_assessments')),
    sa.UniqueConstraint('call_id', 'revision', name='uq_triage_assessments_call_revision')
    )
    op.create_table('triage_decisions',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('call_id', sa.Uuid(), nullable=False),
    sa.Column('call_revision', sa.Integer(), nullable=False),
    sa.Column('priority', sa.Enum('green', 'yellow', 'red', name='priority', native_enum=False, create_constraint=True), nullable=False),
    sa.Column('decided_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('decided_by', sa.Uuid(), nullable=False),
    sa.Column('reviewed_analysis_revision', sa.Integer(), nullable=False),
    sa.Column('reason', sa.String(length=500), nullable=False),
    sa.CheckConstraint('length(reason) > 0', name=op.f('ck_triage_decisions_reason_nonempty')),
    sa.CheckConstraint('reviewed_analysis_revision >= 0 AND call_revision > 0', name=op.f('ck_triage_decisions_revisions_valid')),
    sa.ForeignKeyConstraint(['call_id'], ['calls.id'], name=op.f('fk_triage_decisions_call_id_calls')),
    sa.ForeignKeyConstraint(['decided_by'], ['users.id'], name=op.f('fk_triage_decisions_decided_by_users')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_triage_decisions')),
    sa.UniqueConstraint('call_id', 'call_revision', name='uq_triage_decisions_call_revision')
    )


def downgrade() -> None:
    op.drop_table('triage_decisions')
    op.drop_table('triage_assessments')
    op.drop_index('ix_transcript_segments_call_start', table_name='transcript_segments')
    op.drop_table('transcript_segments')
    op.drop_table('call_facts')
    op.drop_table('call_cards')
    op.drop_index('ix_audit_logs_call_created', table_name='audit_logs')
    op.drop_index('ix_audit_logs_actor_created', table_name='audit_logs')
    op.drop_table('audit_logs')
    op.drop_table('stress_assessments')
    op.drop_index('uq_calls_active_dispatcher', table_name='calls', postgresql_where=sa.text("status = 'active'"))
    op.drop_index('ix_calls_shift_started', table_name='calls')
    op.drop_index('ix_calls_dispatcher_started', table_name='calls')
    op.drop_table('calls')
    op.drop_index('uq_shifts_active_dispatcher', table_name='shifts', postgresql_where=sa.text('ended_at IS NULL'))
    op.drop_index('ix_shifts_dispatcher_started', table_name='shifts')
    op.drop_table('shifts')
    op.drop_index('ix_knowledge_embeddings_model_dimensions', table_name='knowledge_embeddings')
    op.drop_table('knowledge_embeddings')
    op.drop_index('ix_alerts_department_created', table_name='alerts')
    op.drop_table('alerts')
    op.drop_index(op.f('ix_users_department_id'), table_name='users')
    op.drop_table('users')
    op.drop_table('knowledge_chunks')
    op.drop_table('department_aggregates')
    op.drop_table('knowledge_documents')
    op.drop_table('departments')
    # Keep vector installed; other applications may use the extension.
