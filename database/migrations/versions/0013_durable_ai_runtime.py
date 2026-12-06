"""Durable AI runtime schema: 9 runtime tables, indexes, triggers, and job correlation fields.

Revision ID: 0013_durable_ai_runtime
Revises: 0012_sprint_a_global_meta_webhook_routing
Create Date: 2026-12-06 21:30:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0013_durable_ai_runtime"
down_revision: str | Sequence[str] | None = "0012_sprint_a_global_meta_webhook_routing"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UPDATED_AT_TABLES = (
    "ai_sessions",
    "ai_turns",
)

_RUNTIME_TABLES_DROP_ORDER = (
    "ai_provider_attempts",
    "ai_artifacts",
    "ai_approvals",
    "ai_tool_calls",
    "ai_events",
    "ai_checkpoints",
    "ai_messages",
    "ai_turns",
    "ai_sessions",
)


def upgrade() -> None:
    # 1. ai_sessions — durable conversation or task scope
    op.create_table(
        "ai_sessions",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("client_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("parent_session_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("status", sa.Text(), nullable=False, server_default=sa.text("'active'")),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("persona_id", sa.Text(), nullable=False, server_default=sa.text("'musel'")),
        sa.Column("persona_version", sa.Text(), nullable=False, server_default=sa.text("'1.0.0'")),
        sa.Column(
            "provider_policy",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "memory_policy",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("last_sequence", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("last_checkpoint_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("active_turn_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "last_activity_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("retention_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "status IN ('active', 'waiting_approval', 'interrupted', "
            "'completed', 'failed', 'cancelled', 'archived')",
            name="ck_ai_sessions_status",
        ),
        sa.CheckConstraint("last_sequence >= 0", name="ck_ai_sessions_last_sequence"),
        sa.UniqueConstraint("workspace_id", "id", name="uq_ai_sessions_ws_id"),
        sa.ForeignKeyConstraint(
            ["workspace_id", "client_id"],
            ["clients.workspace_id", "clients.id"],
            name="fk_ai_sessions_ws_client",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "project_id"],
            ["projects.workspace_id", "projects.id"],
            name="fk_ai_sessions_ws_project",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "parent_session_id"],
            ["ai_sessions.workspace_id", "ai_sessions.id"],
            name="fk_ai_sessions_ws_parent",
            ondelete="CASCADE",
        ),
    )
    op.execute(
        """
        CREATE INDEX ix_ai_sessions_ws_last_activity
        ON public.ai_sessions (workspace_id, last_activity_at DESC);
        """
    )

    # 2. ai_turns — one user or system request and its execution attempt
    op.create_table(
        "ai_turns",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("turn_number", sa.Integer(), nullable=False),
        sa.Column("idempotency_key", sa.Text(), nullable=True),
        sa.Column(
            "client_message",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("input_blob_ref", sa.Text(), nullable=True),
        sa.Column("input_sha256", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default=sa.text("'queued'")),
        sa.Column("runtime_kind", sa.Text(), nullable=False, server_default=sa.text("'muse'")),
        sa.Column("provider", sa.Text(), nullable=True),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("capability", sa.Text(), nullable=True),
        sa.Column("workflow_run_id", sa.Text(), nullable=True),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default=sa.text("3")),
        sa.Column("stop_requested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("error_summary", sa.Text(), nullable=True),
        sa.Column(
            "usage",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint("turn_number > 0", name="ck_ai_turns_turn_number"),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'waiting_approval', "
            "'interrupted', 'succeeded', 'failed', 'cancelled')",
            name="ck_ai_turns_status",
        ),
        sa.CheckConstraint(
            "runtime_kind IN ('muse', 'openai_compatible', 'local', 'other')",
            name="ck_ai_turns_runtime_kind",
        ),
        sa.CheckConstraint("attempt_count >= 0", name="ck_ai_turns_attempt_count"),
        sa.CheckConstraint("max_attempts > 0", name="ck_ai_turns_max_attempts"),
        sa.UniqueConstraint("session_id", "turn_number", name="uq_ai_turns_session_turn_number"),
        sa.UniqueConstraint("workspace_id", "id", name="uq_ai_turns_ws_id"),
        sa.ForeignKeyConstraint(
            ["workspace_id", "session_id"],
            ["ai_sessions.workspace_id", "ai_sessions.id"],
            name="fk_ai_turns_ws_session",
            ondelete="CASCADE",
        ),
    )
    op.execute(
        """
        CREATE UNIQUE INDEX uq_ai_turns_ws_idempotency
        ON public.ai_turns (workspace_id, idempotency_key)
        WHERE idempotency_key IS NOT NULL;
        """
    )
    op.create_index(
        "ix_ai_turns_ws_status_heartbeat",
        "ai_turns",
        ["workspace_id", "status", "last_heartbeat_at"],
    )
    op.create_index(
        "ix_ai_turns_session_turn_number",
        "ai_turns",
        ["session_id", "turn_number"],
    )

    # 3. ai_messages — normalized conversational and artifact context
    op.create_table(
        "ai_messages",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("turn_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("ordinal", sa.BigInteger(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column(
            "content",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("content_blob_ref", sa.Text(), nullable=True),
        sa.Column("content_sha256", sa.Text(), nullable=False),
        sa.Column("visibility", sa.Text(), nullable=False, server_default=sa.text("'user'")),
        sa.Column("redaction_status", sa.Text(), nullable=False, server_default=sa.text("'clean'")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint("ordinal >= 0", name="ck_ai_messages_ordinal"),
        sa.CheckConstraint(
            "role IN ('system', 'user', 'assistant', 'tool', 'approval', 'artifact')",
            name="ck_ai_messages_role",
        ),
        sa.CheckConstraint(
            "visibility IN ('user', 'operator', 'internal')",
            name="ck_ai_messages_visibility",
        ),
        sa.CheckConstraint(
            "redaction_status IN ('clean', 'redacted', 'pending')",
            name="ck_ai_messages_redaction_status",
        ),
        sa.UniqueConstraint("session_id", "ordinal", name="uq_ai_messages_session_ordinal"),
        sa.ForeignKeyConstraint(
            ["workspace_id", "session_id"],
            ["ai_sessions.workspace_id", "ai_sessions.id"],
            name="fk_ai_messages_ws_session",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "turn_id"],
            ["ai_turns.workspace_id", "ai_turns.id"],
            name="fk_ai_messages_ws_turn",
            ondelete="CASCADE",
        ),
    )
    op.create_index("ix_ai_messages_session_ordinal", "ai_messages", ["session_id", "ordinal"])

    # 4. ai_checkpoints — resumable deterministic boundary snapshots
    op.create_table(
        "ai_checkpoints",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("turn_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("sequence", sa.BigInteger(), nullable=False),
        sa.Column("checkpoint_type", sa.Text(), nullable=False),
        sa.Column(
            "state",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("state_blob_ref", sa.Text(), nullable=True),
        sa.Column("state_sha256", sa.Text(), nullable=False),
        sa.Column(
            "context_summary",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("provider_state_ref", sa.Text(), nullable=True),
        sa.Column("schema_version", sa.Text(), nullable=False, server_default=sa.text("'1.0.0'")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint("sequence >= 0", name="ck_ai_checkpoints_sequence"),
        sa.CheckConstraint(
            "checkpoint_type IN ('turn_start', 'tool_boundary', 'approval_wait', "
            "'compaction', 'turn_complete', 'manual')",
            name="ck_ai_checkpoints_type",
        ),
        sa.UniqueConstraint("session_id", "sequence", name="uq_ai_checkpoints_session_sequence"),
        sa.ForeignKeyConstraint(
            ["workspace_id", "session_id"],
            ["ai_sessions.workspace_id", "ai_sessions.id"],
            name="fk_ai_checkpoints_ws_session",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "turn_id"],
            ["ai_turns.workspace_id", "ai_turns.id"],
            name="fk_ai_checkpoints_ws_turn",
            ondelete="CASCADE",
        ),
    )
    op.execute(
        """
        CREATE INDEX ix_ai_checkpoints_session_sequence
        ON public.ai_checkpoints (session_id, sequence DESC);
        """
    )

    # 5. ai_events — append-only product event projection and replay log
    op.create_table(
        "ai_events",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("turn_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("sequence", sa.BigInteger(), nullable=False),
        sa.Column(
            "event_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
            unique=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("event_type", sa.Text(), nullable=False),
        sa.Column("schema_version", sa.Text(), nullable=False, server_default=sa.text("'1.0.0'")),
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("payload_blob_ref", sa.Text(), nullable=True),
        sa.Column("payload_sha256", sa.Text(), nullable=False),
        sa.Column("visibility", sa.Text(), nullable=False, server_default=sa.text("'user'")),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint("sequence > 0", name="ck_ai_events_sequence"),
        sa.CheckConstraint(
            "visibility IN ('user', 'operator', 'system')",
            name="ck_ai_events_visibility",
        ),
        sa.CheckConstraint(
            "source IN ('api', 'workflow', 'provider', 'tool', 'approval', 'webhook')",
            name="ck_ai_events_source",
        ),
        sa.UniqueConstraint("session_id", "sequence", name="uq_ai_events_session_sequence"),
        sa.ForeignKeyConstraint(
            ["workspace_id", "session_id"],
            ["ai_sessions.workspace_id", "ai_sessions.id"],
            name="fk_ai_events_ws_session",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "turn_id"],
            ["ai_turns.workspace_id", "ai_turns.id"],
            name="fk_ai_events_ws_turn",
            ondelete="CASCADE",
        ),
    )
    op.create_index("ix_ai_events_session_sequence", "ai_events", ["session_id", "sequence"])
    op.execute(
        """
        CREATE INDEX ix_ai_events_ws_created
        ON public.ai_events (workspace_id, created_at DESC);
        """
    )

    # 6. ai_tool_calls — authorization and execution record for every tool call
    op.create_table(
        "ai_tool_calls",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("turn_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("tool_name", sa.Text(), nullable=False),
        sa.Column("tool_version", sa.Text(), nullable=False),
        sa.Column(
            "requested_scope",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "input",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("input_sha256", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default=sa.text("'requested'")),
        sa.Column("approval_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("idempotency_key", sa.Text(), nullable=False),
        sa.Column("result_preview", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("result_blob_ref", sa.Text(), nullable=True),
        sa.Column("result_sha256", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "status IN ('requested', 'approved', 'running', 'succeeded', "
            "'failed', 'denied', 'cancelled')",
            name="ck_ai_tool_calls_status",
        ),
        sa.UniqueConstraint(
            "workspace_id", "idempotency_key", name="uq_ai_tool_calls_ws_idempotency"
        ),
        sa.UniqueConstraint("workspace_id", "id", name="uq_ai_tool_calls_ws_id"),
        sa.ForeignKeyConstraint(
            ["workspace_id", "session_id"],
            ["ai_sessions.workspace_id", "ai_sessions.id"],
            name="fk_ai_tool_calls_ws_session",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "turn_id"],
            ["ai_turns.workspace_id", "ai_turns.id"],
            name="fk_ai_tool_calls_ws_turn",
            ondelete="CASCADE",
        ),
    )
    op.execute(
        """
        CREATE INDEX ix_ai_tool_calls_ws_status_created
        ON public.ai_tool_calls (workspace_id, status, created_at DESC);
        """
    )

    # 7. ai_approvals — hash-bound runtime approval records
    op.create_table(
        "ai_approvals",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("turn_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tool_call_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("approval_type", sa.Text(), nullable=False),
        sa.Column(
            "requested_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("required_permission", sa.Text(), nullable=False),
        sa.Column(
            "scope",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("subject_sha256", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default=sa.text("'pending'")),
        sa.Column(
            "reviewed_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("review_notes", sa.Text(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "approval_type IN ('publish', 'message', 'spend', 'account_change', "
            "'external_write', 'sensitive_data')",
            name="ck_ai_approvals_type",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'expired', 'superseded')",
            name="ck_ai_approvals_status",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "session_id"],
            ["ai_sessions.workspace_id", "ai_sessions.id"],
            name="fk_ai_approvals_ws_session",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "turn_id"],
            ["ai_turns.workspace_id", "ai_turns.id"],
            name="fk_ai_approvals_ws_turn",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "tool_call_id"],
            ["ai_tool_calls.workspace_id", "ai_tool_calls.id"],
            name="fk_ai_approvals_ws_tool_call",
            ondelete="CASCADE",
        ),
    )
    op.execute(
        """
        CREATE UNIQUE INDEX uq_ai_approvals_pending_tool_call
        ON public.ai_approvals (tool_call_id)
        WHERE status = 'pending';
        """
    )
    op.create_index(
        "ix_ai_approvals_ws_status_expires",
        "ai_approvals",
        ["workspace_id", "status", "expires_at"],
    )

    # 8. ai_artifacts — typed outputs passed between parent and child workflows
    op.create_table(
        "ai_artifacts",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("turn_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("artifact_type", sa.Text(), nullable=False),
        sa.Column("schema_id", sa.Text(), nullable=False),
        sa.Column("schema_version", sa.Text(), nullable=False),
        sa.Column("data", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("blob_ref", sa.Text(), nullable=True),
        sa.Column("content_sha256", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default=sa.text("'draft'")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("superseded_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('draft', 'validated', 'needs_review', 'approved', 'superseded', 'failed')",
            name="ck_ai_artifacts_status",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "session_id"],
            ["ai_sessions.workspace_id", "ai_sessions.id"],
            name="fk_ai_artifacts_ws_session",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "turn_id"],
            ["ai_turns.workspace_id", "ai_turns.id"],
            name="fk_ai_artifacts_ws_turn",
            ondelete="CASCADE",
        ),
    )
    op.execute(
        """
        CREATE INDEX ix_ai_artifacts_ws_type_created
        ON public.ai_artifacts (workspace_id, artifact_type, created_at DESC);
        """
    )

    # 9. ai_provider_attempts — provider call and retry attempt ledger
    op.create_table(
        "ai_provider_attempts",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("turn_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("capability", sa.Text(), nullable=False),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default=sa.text("'started'")),
        sa.Column("request_sha256", sa.Text(), nullable=False),
        sa.Column("response_blob_ref", sa.Text(), nullable=True),
        sa.Column(
            "usage",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("attempt_number > 0", name="ck_ai_provider_attempts_number"),
        sa.CheckConstraint(
            "status IN ('started', 'succeeded', 'retryable_failure', 'fatal_failure', 'cancelled')",
            name="ck_ai_provider_attempts_status",
        ),
        sa.CheckConstraint(
            "latency_ms IS NULL OR latency_ms >= 0",
            name="ck_ai_provider_attempts_latency",
        ),
        sa.UniqueConstraint(
            "turn_id", "attempt_number", name="uq_ai_provider_attempts_turn_number"
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "session_id"],
            ["ai_sessions.workspace_id", "ai_sessions.id"],
            name="fk_ai_provider_attempts_ws_session",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "turn_id"],
            ["ai_turns.workspace_id", "ai_turns.id"],
            name="fk_ai_provider_attempts_ws_turn",
            ondelete="CASCADE",
        ),
    )
    op.create_index(
        "ix_ai_provider_attempts_ws_session_turn",
        "ai_provider_attempts",
        ["workspace_id", "session_id", "turn_id"],
    )

    # 10. updated_at triggers on mutable projection tables
    for tbl in _UPDATED_AT_TABLES:
        op.execute(
            f"""
            CREATE TRIGGER trg_{tbl}_updated_at
            BEFORE UPDATE ON public.{tbl}
            FOR EACH ROW
            EXECUTE FUNCTION public.set_updated_at();
            """
        )

    # 11. Additive correlation fields + indexes on worker_jobs and video_generation_jobs
    op.add_column(
        "worker_jobs",
        sa.Column("ai_session_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "worker_jobs",
        sa.Column("ai_turn_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "worker_jobs",
        sa.Column("workflow_run_id", sa.Text(), nullable=True),
    )
    op.create_index(
        "ix_worker_jobs_ws_ai_session",
        "worker_jobs",
        ["workspace_id", "ai_session_id"],
    )
    op.create_index(
        "ix_worker_jobs_workflow_run_id",
        "worker_jobs",
        ["workflow_run_id"],
    )

    op.add_column(
        "video_generation_jobs",
        sa.Column("ai_session_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "video_generation_jobs",
        sa.Column("ai_turn_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "video_generation_jobs",
        sa.Column("workflow_run_id", sa.Text(), nullable=True),
    )
    op.create_index(
        "ix_video_generation_jobs_ws_ai_session",
        "video_generation_jobs",
        ["workspace_id", "ai_session_id"],
    )
    op.create_index(
        "ix_video_generation_jobs_workflow_run_id",
        "video_generation_jobs",
        ["workflow_run_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_video_generation_jobs_workflow_run_id", table_name="video_generation_jobs")
    op.drop_index("ix_video_generation_jobs_ws_ai_session", table_name="video_generation_jobs")
    op.drop_column("video_generation_jobs", "workflow_run_id")
    op.drop_column("video_generation_jobs", "ai_turn_id")
    op.drop_column("video_generation_jobs", "ai_session_id")

    op.drop_index("ix_worker_jobs_workflow_run_id", table_name="worker_jobs")
    op.drop_index("ix_worker_jobs_ws_ai_session", table_name="worker_jobs")
    op.drop_column("worker_jobs", "workflow_run_id")
    op.drop_column("worker_jobs", "ai_turn_id")
    op.drop_column("worker_jobs", "ai_session_id")

    for tbl in reversed(_UPDATED_AT_TABLES):
        op.execute(f"DROP TRIGGER IF EXISTS trg_{tbl}_updated_at ON public.{tbl};")

    for tbl in _RUNTIME_TABLES_DROP_ORDER:
        op.drop_table(tbl)
