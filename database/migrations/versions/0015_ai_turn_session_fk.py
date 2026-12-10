"""Bind AI child-table turn references to (workspace_id, session_id, turn_id).

Revision ID: 0015_ai_turn_session_fk
Revises: 0014_ai_runtime_rls
Create Date: 2026-12-07 00:00:00

Replaces the (workspace_id, turn_id) foreign keys on all seven AI child
tables with (workspace_id, session_id, turn_id) references against a new
unique key on ai_turns. A turn from another session in the same workspace
no longer satisfies the constraint, so checkpoints selected under session A
cannot be deleted by session B's turn cascade. Rows with NULL turn_id
(session-level rows) remain unconstrained, as before.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0015_ai_turn_session_fk"
down_revision: str | Sequence[str] | None = "0014_ai_runtime_rls"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CHILD_TABLES = (
    "ai_messages",
    "ai_checkpoints",
    "ai_events",
    "ai_tool_calls",
    "ai_approvals",
    "ai_artifacts",
    "ai_provider_attempts",
)

_OLD_FK_NAMES = {
    "ai_messages": "fk_ai_messages_ws_turn",
    "ai_checkpoints": "fk_ai_checkpoints_ws_turn",
    "ai_events": "fk_ai_events_ws_turn",
    "ai_tool_calls": "fk_ai_tool_calls_ws_turn",
    "ai_approvals": "fk_ai_approvals_ws_turn",
    "ai_artifacts": "fk_ai_artifacts_ws_turn",
    "ai_provider_attempts": "fk_ai_provider_attempts_ws_turn",
}

_NEW_FK_NAMES = {
    "ai_messages": "fk_ai_messages_ws_session_turn",
    "ai_checkpoints": "fk_ai_checkpoints_ws_session_turn",
    "ai_events": "fk_ai_events_ws_session_turn",
    "ai_tool_calls": "fk_ai_tool_calls_ws_session_turn",
    "ai_approvals": "fk_ai_approvals_ws_session_turn",
    "ai_artifacts": "fk_ai_artifacts_ws_session_turn",
    "ai_provider_attempts": "fk_ai_provider_attempts_ws_session_turn",
}


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_ai_turns_ws_session_id",
        "ai_turns",
        ["workspace_id", "session_id", "id"],
    )
    for table in _CHILD_TABLES:
        op.drop_constraint(_OLD_FK_NAMES[table], table, type_="foreignkey")
        op.create_foreign_key(
            _NEW_FK_NAMES[table],
            table,
            "ai_turns",
            ["workspace_id", "session_id", "turn_id"],
            ["workspace_id", "session_id", "id"],
            ondelete="CASCADE",
        )


def downgrade() -> None:
    for table in reversed(_CHILD_TABLES):
        op.drop_constraint(_NEW_FK_NAMES[table], table, type_="foreignkey")
        op.create_foreign_key(
            _OLD_FK_NAMES[table],
            table,
            "ai_turns",
            ["workspace_id", "turn_id"],
            ["workspace_id", "id"],
            ondelete="CASCADE",
        )
    op.drop_constraint("uq_ai_turns_ws_session_id", "ai_turns", type_="unique")
