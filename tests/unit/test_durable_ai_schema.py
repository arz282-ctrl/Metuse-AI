"""Unit tests for durable AI runtime ORM schema, Alembic migrations, and RLS SQL suite."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import CheckConstraint, ForeignKeyConstraint, UniqueConstraint

from database.models import (
    AiApproval,
    AiArtifact,
    AiCheckpoint,
    AiEvent,
    AiMessage,
    AiProviderAttempt,
    AiSession,
    AiToolCall,
    AiTurn,
    Base,
    VideoGenerationJob,
    WorkerJob,
)

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS_DIR = REPO_ROOT / "database" / "migrations" / "versions"
SQL_RLS_TEST_PATH = REPO_ROOT / "database" / "tests" / "ai_runtime_rls.sql"

EXPECTED_AI_RUNTIME_TABLES = (
    "ai_sessions",
    "ai_turns",
    "ai_messages",
    "ai_checkpoints",
    "ai_events",
    "ai_tool_calls",
    "ai_approvals",
    "ai_artifacts",
    "ai_provider_attempts",
)


def _load_migration(filename: str) -> ModuleType:
    path = MIGRATIONS_DIR / filename
    assert path.is_file(), f"Missing migration file: {path}"
    spec = importlib.util.spec_from_file_location(filename.removesuffix(".py"), path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _unique_col_sets(table_name: str) -> set[tuple[str, ...]]:
    table = Base.metadata.tables[table_name]
    sets: set[tuple[str, ...]] = set()
    for constraint in table.constraints:
        if isinstance(constraint, UniqueConstraint):
            sets.add(tuple(col.name for col in constraint.columns))
    return sets


def _check_names(table_name: str) -> set[str]:
    table = Base.metadata.tables[table_name]
    return {
        str(c.name)
        for c in table.constraints
        if isinstance(c, CheckConstraint) and c.name is not None
    }


def _composite_fk_map(table_name: str) -> dict[tuple[str, ...], tuple[str, ...]]:
    table = Base.metadata.tables[table_name]
    fks: dict[tuple[str, ...], tuple[str, ...]] = {}
    for constraint in table.constraints:
        if isinstance(constraint, ForeignKeyConstraint) and len(constraint.elements) >= 2:
            src = tuple(el.parent.name for el in constraint.elements)
            dst = tuple(f"{el.column.table.name}.{el.column.name}" for el in constraint.elements)
            fks[src] = dst
    return fks


def _index_map(table_name: str) -> dict[str, tuple[tuple[str, ...], bool]]:
    table = Base.metadata.tables[table_name]
    return {
        str(idx.name): (tuple(col.name for col in idx.columns), bool(idx.unique))
        for idx in table.indexes
        if idx.name is not None
    }


def test_all_nine_durable_ai_tables_registered_in_metadata() -> None:
    model_classes = (
        AiSession,
        AiTurn,
        AiMessage,
        AiCheckpoint,
        AiEvent,
        AiToolCall,
        AiApproval,
        AiArtifact,
        AiProviderAttempt,
    )
    assert tuple(cls.__tablename__ for cls in model_classes) == EXPECTED_AI_RUNTIME_TABLES
    for table_name in EXPECTED_AI_RUNTIME_TABLES:
        assert table_name in Base.metadata.tables
        assert "workspace_id" in Base.metadata.tables[table_name].columns


def test_ai_sessions_columns_constraints_and_indexes() -> None:
    table = Base.metadata.tables["ai_sessions"]
    expected_cols = {
        "id",
        "workspace_id",
        "client_id",
        "project_id",
        "created_by_user_id",
        "parent_session_id",
        "status",
        "title",
        "persona_id",
        "persona_version",
        "provider_policy",
        "memory_policy",
        "metadata",
        "last_sequence",
        "last_checkpoint_id",
        "active_turn_id",
        "started_at",
        "last_activity_at",
        "completed_at",
        "archived_at",
        "retention_until",
        "created_at",
        "updated_at",
    }
    assert expected_cols.issubset(set(table.columns.keys()))
    assert ("workspace_id", "id") in _unique_col_sets("ai_sessions")
    assert {"ck_ai_sessions_status", "ck_ai_sessions_last_sequence"}.issubset(
        _check_names("ai_sessions")
    )

    fks = _composite_fk_map("ai_sessions")
    assert fks[("workspace_id", "client_id")] == ("clients.workspace_id", "clients.id")
    assert fks[("workspace_id", "project_id")] == ("projects.workspace_id", "projects.id")
    assert fks[("workspace_id", "parent_session_id")] == (
        "ai_sessions.workspace_id",
        "ai_sessions.id",
    )

    indexes = _index_map("ai_sessions")
    assert indexes["ix_ai_sessions_ws_last_activity"] == (
        ("workspace_id", "last_activity_at"),
        False,
    )


def test_ai_turns_columns_constraints_and_partial_idempotency_index() -> None:
    table = Base.metadata.tables["ai_turns"]
    expected_cols = {
        "id",
        "session_id",
        "workspace_id",
        "turn_number",
        "idempotency_key",
        "client_message",
        "input_blob_ref",
        "input_sha256",
        "status",
        "runtime_kind",
        "provider",
        "model",
        "capability",
        "workflow_run_id",
        "attempt_count",
        "max_attempts",
        "stop_requested_at",
        "started_at",
        "completed_at",
        "last_heartbeat_at",
        "error_code",
        "error_summary",
        "usage",
        "created_at",
        "updated_at",
    }
    assert expected_cols.issubset(set(table.columns.keys()))
    assert table.columns["idempotency_key"].nullable is True

    uniques = _unique_col_sets("ai_turns")
    assert ("session_id", "turn_number") in uniques
    assert ("workspace_id", "id") in uniques
    assert {
        "ck_ai_turns_status",
        "ck_ai_turns_runtime_kind",
        "ck_ai_turns_turn_number",
        "ck_ai_turns_attempt_count",
        "ck_ai_turns_max_attempts",
    }.issubset(_check_names("ai_turns"))

    fks = _composite_fk_map("ai_turns")
    assert fks[("workspace_id", "session_id")] == ("ai_sessions.workspace_id", "ai_sessions.id")

    indexes = _index_map("ai_turns")
    assert indexes["uq_ai_turns_ws_idempotency"] == (("workspace_id", "idempotency_key"), True)
    assert indexes["ix_ai_turns_ws_status_heartbeat"] == (
        ("workspace_id", "status", "last_heartbeat_at"),
        False,
    )
    assert indexes["ix_ai_turns_session_turn_number"] == (("session_id", "turn_number"), False)

    partial_idx = next(idx for idx in table.indexes if idx.name == "uq_ai_turns_ws_idempotency")
    where_clause = partial_idx.dialect_options["postgresql"]["where"]
    assert "idempotency_key IS NOT NULL" in str(where_clause)


def test_ai_messages_checkpoints_and_events_schema() -> None:
    # ai_messages
    msg_cols = set(Base.metadata.tables["ai_messages"].columns.keys())
    assert {
        "id",
        "session_id",
        "turn_id",
        "workspace_id",
        "ordinal",
        "role",
        "content",
        "content_blob_ref",
        "content_sha256",
        "visibility",
        "redaction_status",
        "created_at",
    }.issubset(msg_cols)
    assert ("session_id", "ordinal") in _unique_col_sets("ai_messages")
    assert {
        "ck_ai_messages_role",
        "ck_ai_messages_visibility",
        "ck_ai_messages_redaction_status",
    }.issubset(_check_names("ai_messages"))
    msg_fks = _composite_fk_map("ai_messages")
    assert msg_fks[("workspace_id", "session_id")] == (
        "ai_sessions.workspace_id",
        "ai_sessions.id",
    )
    assert msg_fks[("workspace_id", "session_id", "turn_id")] == (
        "ai_turns.workspace_id",
        "ai_turns.session_id",
        "ai_turns.id",
    )
    assert _index_map("ai_messages")["ix_ai_messages_session_ordinal"] == (
        ("session_id", "ordinal"),
        False,
    )

    # ai_checkpoints
    ckpt_cols = set(Base.metadata.tables["ai_checkpoints"].columns.keys())
    assert {
        "id",
        "session_id",
        "turn_id",
        "workspace_id",
        "sequence",
        "checkpoint_type",
        "state",
        "state_blob_ref",
        "state_sha256",
        "context_summary",
        "provider_state_ref",
        "schema_version",
        "created_at",
    }.issubset(ckpt_cols)
    assert ("session_id", "sequence") in _unique_col_sets("ai_checkpoints")
    assert "ck_ai_checkpoints_type" in _check_names("ai_checkpoints")
    ckpt_fks = _composite_fk_map("ai_checkpoints")
    assert ckpt_fks[("workspace_id", "session_id")] == (
        "ai_sessions.workspace_id",
        "ai_sessions.id",
    )
    assert ckpt_fks[("workspace_id", "session_id", "turn_id")] == (
        "ai_turns.workspace_id",
        "ai_turns.session_id",
        "ai_turns.id",
    )
    assert _index_map("ai_checkpoints")["ix_ai_checkpoints_session_sequence"] == (
        ("session_id", "sequence"),
        False,
    )

    # ai_events
    ev_table = Base.metadata.tables["ai_events"]
    assert {
        "id",
        "session_id",
        "turn_id",
        "workspace_id",
        "sequence",
        "event_id",
        "event_type",
        "schema_version",
        "payload",
        "payload_blob_ref",
        "payload_sha256",
        "visibility",
        "source",
        "created_at",
    }.issubset(set(ev_table.columns.keys()))
    assert ev_table.columns["event_id"].unique is True
    assert ("session_id", "sequence") in _unique_col_sets("ai_events")
    assert {"ck_ai_events_sequence", "ck_ai_events_visibility", "ck_ai_events_source"}.issubset(
        _check_names("ai_events")
    )
    ev_fks = _composite_fk_map("ai_events")
    assert ev_fks[("workspace_id", "session_id")] == (
        "ai_sessions.workspace_id",
        "ai_sessions.id",
    )
    assert ev_fks[("workspace_id", "session_id", "turn_id")] == (
        "ai_turns.workspace_id",
        "ai_turns.session_id",
        "ai_turns.id",
    )
    ev_indexes = _index_map("ai_events")
    assert ev_indexes["ix_ai_events_session_sequence"] == (("session_id", "sequence"), False)
    assert ev_indexes["ix_ai_events_ws_created"] == (("workspace_id", "created_at"), False)


def test_ai_tool_calls_approvals_artifacts_and_provider_attempts_schema() -> None:
    # ai_tool_calls
    tc_cols = set(Base.metadata.tables["ai_tool_calls"].columns.keys())
    assert {
        "id",
        "session_id",
        "turn_id",
        "workspace_id",
        "tool_name",
        "tool_version",
        "requested_scope",
        "input",
        "input_sha256",
        "status",
        "approval_id",
        "idempotency_key",
        "result_preview",
        "result_blob_ref",
        "result_sha256",
        "started_at",
        "completed_at",
        "created_at",
    }.issubset(tc_cols)
    assert ("workspace_id", "idempotency_key") in _unique_col_sets("ai_tool_calls")
    assert ("workspace_id", "id") in _unique_col_sets("ai_tool_calls")
    assert "ck_ai_tool_calls_status" in _check_names("ai_tool_calls")
    assert _index_map("ai_tool_calls")["ix_ai_tool_calls_ws_status_created"] == (
        ("workspace_id", "status", "created_at"),
        False,
    )

    # ai_approvals
    app_table = Base.metadata.tables["ai_approvals"]
    assert {
        "id",
        "workspace_id",
        "session_id",
        "turn_id",
        "tool_call_id",
        "approval_type",
        "requested_by_user_id",
        "required_permission",
        "scope",
        "subject_sha256",
        "status",
        "reviewed_by_user_id",
        "review_notes",
        "expires_at",
        "decided_at",
        "created_at",
    }.issubset(set(app_table.columns.keys()))
    assert {"ck_ai_approvals_type", "ck_ai_approvals_status"}.issubset(_check_names("ai_approvals"))
    app_fks = _composite_fk_map("ai_approvals")
    assert app_fks[("workspace_id", "tool_call_id")] == (
        "ai_tool_calls.workspace_id",
        "ai_tool_calls.id",
    )
    app_indexes = _index_map("ai_approvals")
    assert app_indexes["uq_ai_approvals_pending_tool_call"] == (("tool_call_id",), True)
    assert app_indexes["ix_ai_approvals_ws_status_expires"] == (
        ("workspace_id", "status", "expires_at"),
        False,
    )
    pending_idx = next(
        idx for idx in app_table.indexes if idx.name == "uq_ai_approvals_pending_tool_call"
    )
    assert "status = 'pending'" in str(pending_idx.dialect_options["postgresql"]["where"])

    # ai_artifacts
    art_cols = set(Base.metadata.tables["ai_artifacts"].columns.keys())
    assert {
        "id",
        "workspace_id",
        "session_id",
        "turn_id",
        "artifact_type",
        "schema_id",
        "schema_version",
        "data",
        "blob_ref",
        "content_sha256",
        "status",
        "created_at",
        "superseded_at",
    }.issubset(art_cols)
    assert "ck_ai_artifacts_status" in _check_names("ai_artifacts")
    assert _index_map("ai_artifacts")["ix_ai_artifacts_ws_type_created"] == (
        ("workspace_id", "artifact_type", "created_at"),
        False,
    )

    # ai_provider_attempts
    att_cols = set(Base.metadata.tables["ai_provider_attempts"].columns.keys())
    assert {
        "id",
        "workspace_id",
        "session_id",
        "turn_id",
        "provider",
        "model",
        "capability",
        "attempt_number",
        "status",
        "request_sha256",
        "response_blob_ref",
        "usage",
        "latency_ms",
        "error_code",
        "created_at",
        "completed_at",
    }.issubset(att_cols)
    assert ("turn_id", "attempt_number") in _unique_col_sets("ai_provider_attempts")
    assert {
        "ck_ai_provider_attempts_number",
        "ck_ai_provider_attempts_status",
        "ck_ai_provider_attempts_latency",
    }.issubset(_check_names("ai_provider_attempts"))


def test_worker_jobs_and_video_generation_jobs_have_ai_correlation_columns() -> None:
    for cls, table_name in (
        (WorkerJob, "worker_jobs"),
        (VideoGenerationJob, "video_generation_jobs"),
    ):
        assert cls.__tablename__ == table_name
        table = Base.metadata.tables[table_name]
        for col_name in ("ai_session_id", "ai_turn_id", "workflow_run_id"):
            assert col_name in table.columns
            assert table.columns[col_name].nullable is True
        indexes = _index_map(table_name)
        assert f"ix_{table_name}_ws_ai_session" in indexes
        assert f"ix_{table_name}_workflow_run_id" in indexes


def test_alembic_migrations_0013_and_0014_chain_and_security_controls() -> None:
    m0013 = _load_migration("0013_durable_ai_runtime.py")
    m0014 = _load_migration("0014_ai_runtime_rls.py")

    assert m0013.revision == "0013_durable_ai_runtime"
    assert m0013.down_revision == "0012_sprint_a_global_meta_webhook_routing"
    assert callable(m0013.upgrade)
    assert callable(m0013.downgrade)

    assert m0014.revision == "0014_ai_runtime_rls"
    assert m0014.down_revision == "0013_durable_ai_runtime"
    assert callable(m0014.upgrade)
    assert callable(m0014.downgrade)

    # Verify full Alembic script directory has a single clean head at 0015_ai_turn_session_fk
    alembic_cfg = Config()
    alembic_cfg.set_main_option("script_location", str(REPO_ROOT / "database" / "migrations"))
    script_dir = ScriptDirectory.from_config(alembic_cfg)
    assert script_dir.get_heads() == ["0015_ai_turn_session_fk"]

    src_0013 = (MIGRATIONS_DIR / "0013_durable_ai_runtime.py").read_text(encoding="utf-8")
    for tbl in EXPECTED_AI_RUNTIME_TABLES:
        assert f'"{tbl}"' in src_0013
    assert "uq_ai_turns_ws_idempotency" in src_0013
    assert "uq_ai_approvals_pending_tool_call" in src_0013
    assert "set_updated_at()" in src_0013
    assert "worker_jobs" in src_0013
    assert "video_generation_jobs" in src_0013
    assert "def downgrade()" in src_0013

    src_0014 = (MIGRATIONS_DIR / "0014_ai_runtime_rls.py").read_text(encoding="utf-8")
    assert "ENABLE ROW LEVEL SECURITY" in src_0014
    assert "FORCE ROW LEVEL SECURITY" in src_0014
    assert "REVOKE ALL" in src_0014
    assert "anon" in src_0014
    assert "authenticated" in src_0014
    assert "current_app_workspace_id()" in src_0014
    assert "allocate_ai_session_sequence" in src_0014
    assert "FOR UPDATE" in src_0014
    assert "SECURITY DEFINER" in src_0014
    assert "REVOKE UPDATE, TRUNCATE ON public.ai_events" in src_0014
    assert "def downgrade()" in src_0014


def test_migration_0015_binds_turn_references_to_session() -> None:
    m0015 = _load_migration("0015_ai_turn_session_fk.py")

    assert m0015.revision == "0015_ai_turn_session_fk"
    assert m0015.down_revision == "0014_ai_runtime_rls"
    assert callable(m0015.upgrade)
    assert callable(m0015.downgrade)

    # ORM: ai_turns exposes the composite unique key the child FKs target.
    assert ("workspace_id", "session_id", "id") in _unique_col_sets("ai_turns")

    # ORM: every child table references the turn through its own session.
    child_tables = (
        "ai_messages",
        "ai_checkpoints",
        "ai_events",
        "ai_tool_calls",
        "ai_approvals",
        "ai_artifacts",
        "ai_provider_attempts",
    )
    for table_name in child_tables:
        fk_map = _composite_fk_map(table_name)
        assert fk_map.get(("workspace_id", "session_id", "turn_id")) == (
            "ai_turns.workspace_id",
            "ai_turns.session_id",
            "ai_turns.id",
        ), f"{table_name} turn reference is not session-scoped"

    src_0015 = (MIGRATIONS_DIR / "0015_ai_turn_session_fk.py").read_text(encoding="utf-8")
    assert "uq_ai_turns_ws_session_id" in src_0015
    assert "fk_ai_messages_ws_session_turn" in src_0015
    assert "def downgrade()" in src_0015


def test_sql_rls_test_suite_covers_positive_negative_and_append_only() -> None:
    assert SQL_RLS_TEST_PATH.is_file()
    sql = SQL_RLS_TEST_PATH.read_text(encoding="utf-8")
    assert "BEGIN;" in sql and "ROLLBACK;" in sql
    assert "SET LOCAL ROLE metuse_app;" in sql
    assert "allocate_ai_session_sequence" in sql
    assert "UPDATE public.ai_events" in sql
    assert "app.current_workspace_id" in sql
    assert "Cross-tenant" in sql
    assert "Fail-open" in sql
    for tbl in EXPECTED_AI_RUNTIME_TABLES:
        assert tbl in sql
