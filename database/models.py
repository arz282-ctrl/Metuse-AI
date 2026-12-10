"""SQLAlchemy 2.0 ORM metadata for Metuse AI PostgreSQL schema."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Declarative base for all Metuse AI database models."""


class User(Base):
    __tablename__ = "users"

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    email: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    password_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    full_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    avatar_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class UserIdentity(Base):
    __tablename__ = "user_identities"
    __table_args__ = (
        CheckConstraint(
            "provider IN ('email', 'meta', 'supabase', 'google')",
            name="ck_user_identities_provider",
        ),
        UniqueConstraint(
            "provider", "provider_subject", name="uq_user_identities_provider_subject"
        ),
        UniqueConstraint("user_id", "provider", name="uq_user_identities_user_provider"),
        Index("ix_user_identities_user_id", "user_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    provider_subject: Mapped[str] = mapped_column(Text, nullable=False)
    token_secret_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class Role(Base):
    __tablename__ = "roles"
    __table_args__ = (
        CheckConstraint(
            "name IN ('agency_owner', 'agency_admin', 'agency_member', "
            "'creator_owner', 'client_reviewer', 'client_viewer')",
            name="ck_roles_name",
        ),
        CheckConstraint("scope IN ('workspace', 'client')", name="ck_roles_scope"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    name: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    scope: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    permissions: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class Workspace(Base):
    __tablename__ = "workspaces"
    __table_args__ = (
        CheckConstraint("workspace_type IN ('agency', 'creator')", name="ck_workspaces_type"),
        CheckConstraint("max_members BETWEEN 1 AND 5", name="ck_workspaces_max_members"),
        Index("ix_workspaces_created_by_user_id", "created_by_user_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    slug: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    workspace_type: Mapped[str] = mapped_column(Text, nullable=False)
    max_members: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("5"))
    created_by_user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class WorkspaceMembership(Base):
    __tablename__ = "workspace_memberships"
    __table_args__ = (
        CheckConstraint(
            "status IN ('active', 'invited', 'suspended', 'removed')",
            name="ck_workspace_memberships_status",
        ),
        UniqueConstraint("workspace_id", "user_id", name="uq_workspace_memberships_ws_user"),
        Index("ix_workspace_memberships_user_id", "user_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    role_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("roles.id", ondelete="RESTRICT"), nullable=False
    )
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'active'"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class Client(Base):
    __tablename__ = "clients"
    __table_args__ = (
        CheckConstraint("status IN ('active', 'paused', 'archived')", name="ck_clients_status"),
        UniqueConstraint("workspace_id", "slug", name="uq_clients_workspace_slug"),
        UniqueConstraint("workspace_id", "id", name="uq_clients_workspace_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    slug: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'active'"))
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class ClientMembership(Base):
    __tablename__ = "client_memberships"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "client_id"],
            ["clients.workspace_id", "clients.id"],
            name="fk_client_memberships_ws_client",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "user_id"],
            ["workspace_memberships.workspace_id", "workspace_memberships.user_id"],
            name="fk_client_memberships_ws_member",
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "workspace_id", "client_id", "user_id", name="uq_client_memberships_ws_client_user"
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    workspace_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    client_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    user_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    role_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("roles.id", ondelete="RESTRICT"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class BrandProfile(Base):
    __tablename__ = "brand_profiles"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "client_id"],
            ["clients.workspace_id", "clients.id"],
            name="fk_brand_profiles_ws_client",
            ondelete="CASCADE",
        ),
        UniqueConstraint("workspace_id", "client_id", name="uq_brand_profiles_ws_client"),
        UniqueConstraint("workspace_id", "client_id", "id", name="uq_brand_profiles_ws_client_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    workspace_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    client_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    brand_name: Mapped[str] = mapped_column(Text, nullable=False)
    tone_of_voice: Mapped[str | None] = mapped_column(Text, nullable=True)
    target_audience: Mapped[str | None] = mapped_column(Text, nullable=True)
    color_palette: Mapped[list[Any] | dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    guidelines: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class BrandAsset(Base):
    __tablename__ = "brand_assets"
    __table_args__ = (
        CheckConstraint(
            "asset_type IN ('logo', 'palette', 'font', 'guideline', 'product_reference', 'other')",
            name="ck_brand_assets_type",
        ),
        CheckConstraint("size_bytes >= 0", name="ck_brand_assets_size_bytes"),
        ForeignKeyConstraint(
            ["workspace_id", "client_id"],
            ["clients.workspace_id", "clients.id"],
            name="fk_brand_assets_ws_client",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "client_id", "brand_profile_id"],
            ["brand_profiles.workspace_id", "brand_profiles.client_id", "brand_profiles.id"],
            name="fk_brand_assets_ws_client_brand",
            ondelete="CASCADE",
        ),
        UniqueConstraint("storage_bucket", "storage_key", name="uq_brand_assets_bucket_key"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    workspace_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    client_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    brand_profile_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    asset_type: Mapped[str] = mapped_column(Text, nullable=False)
    filename: Mapped[str] = mapped_column(Text, nullable=False)
    mime_type: Mapped[str] = mapped_column(Text, nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    storage_bucket: Mapped[str] = mapped_column(Text, nullable=False)
    storage_key: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_workspace_created", "workspace_id", "created_at"),
        Index("ix_audit_logs_actor_created", "actor_user_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    workspace_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    client_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    actor_user_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    action: Mapped[str] = mapped_column(Text, nullable=False)
    target_type: Mapped[str] = mapped_column(Text, nullable=False)
    target_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    request_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class SkillDefinition(Base):
    __tablename__ = "skill_definitions"

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    skill_id: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    display_name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class SkillVersion(Base):
    __tablename__ = "skill_versions"
    __table_args__ = (
        UniqueConstraint("skill_definition_id", "version", name="uq_skill_versions_def_version"),
        Index("ix_skill_versions_def_active", "skill_definition_id", "is_active"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    skill_definition_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("skill_definitions.id", ondelete="CASCADE"),
        nullable=False,
    )
    version: Mapped[str] = mapped_column(Text, nullable=False)
    content_sha256: Mapped[str] = mapped_column(Text, nullable=False)
    source_path: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class WorkerJob(Base):
    __tablename__ = "worker_jobs"
    __table_args__ = (
        CheckConstraint(
            "task_type IN ('research', 'writing', 'seo_aeo', 'media_plan')",
            name="ck_worker_jobs_task_type",
        ),
        CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'failed', 'needs_review')",
            name="ck_worker_jobs_status",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "client_id"],
            ["clients.workspace_id", "clients.id"],
            name="fk_worker_jobs_ws_client",
            ondelete="CASCADE",
        ),
        UniqueConstraint("workspace_id", "id", name="uq_worker_jobs_ws_id"),
        Index("ix_worker_jobs_ws_created", "workspace_id", "created_at"),
        Index("ix_worker_jobs_ws_client", "workspace_id", "client_id"),
        Index("ix_worker_jobs_ws_ai_session", "workspace_id", "ai_session_id"),
        Index("ix_worker_jobs_workflow_run_id", "workflow_run_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    client_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    actor_user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    brand_profile_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    ai_session_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    ai_turn_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    workflow_run_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    task_type: Mapped[str] = mapped_column(Text, nullable=False)
    skill_id: Mapped[str] = mapped_column(Text, nullable=False)
    skill_version: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'queued'"))
    idempotency_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    requested_output_schema: Mapped[str] = mapped_column(Text, nullable=False)
    input_payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    output_payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    warnings: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    error_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class ModelRun(Base):
    __tablename__ = "model_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('succeeded', 'failed', 'rate_limited')",
            name="ck_model_runs_status",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "worker_job_id"],
            ["worker_jobs.workspace_id", "worker_jobs.id"],
            name="fk_model_runs_ws_job",
            ondelete="CASCADE",
        ),
        UniqueConstraint("workspace_id", "id", name="uq_model_runs_ws_id"),
        Index("ix_model_runs_ws_created", "workspace_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    client_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    worker_job_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[str] = mapped_column(Text, nullable=False)
    capability: Mapped[str] = mapped_column(Text, nullable=False)
    prompt_version: Mapped[str] = mapped_column(Text, nullable=False)
    schema_version: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    input_units: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    output_units: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    estimated_cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    error_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class UsageRecord(Base):
    __tablename__ = "usage_records"
    __table_args__ = (
        CheckConstraint("input_units >= 0 AND output_units >= 0", name="ck_usage_records_units"),
        ForeignKeyConstraint(
            ["workspace_id", "worker_job_id"],
            ["worker_jobs.workspace_id", "worker_jobs.id"],
            name="fk_usage_records_ws_job",
            ondelete="SET NULL",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "video_job_id"],
            ["video_generation_jobs.workspace_id", "video_generation_jobs.id"],
            name="fk_usage_records_ws_video_job",
            ondelete="SET NULL",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "render_job_id"],
            ["render_jobs.workspace_id", "render_jobs.id"],
            name="fk_usage_records_ws_render_job",
            ondelete="SET NULL",
        ),
        Index("ix_usage_records_ws_period", "workspace_id", "billing_period"),
        Index("ix_usage_records_ws_client_period", "workspace_id", "client_id", "billing_period"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    client_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    worker_job_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    video_job_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    render_job_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    model_run_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[str] = mapped_column(Text, nullable=False)
    capability: Mapped[str] = mapped_column(Text, nullable=False)
    input_units: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    output_units: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    estimated_cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), nullable=False, server_default=text("0")
    )
    billing_period: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class WorkspaceBudget(Base):
    __tablename__ = "workspace_budgets"
    __table_args__ = (
        CheckConstraint(
            "(monthly_unit_limit IS NULL OR monthly_unit_limit >= 0) "
            "AND (monthly_cost_limit_usd IS NULL OR monthly_cost_limit_usd >= 0)",
            name="ck_workspace_budgets_non_negative",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "client_id"],
            ["clients.workspace_id", "clients.id"],
            name="fk_workspace_budgets_ws_client",
            ondelete="CASCADE",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    client_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    monthly_unit_limit: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    monthly_cost_limit_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    provider_kill_switch: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class ResearchReport(Base):
    __tablename__ = "research_reports"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "worker_job_id"],
            ["worker_jobs.workspace_id", "worker_jobs.id"],
            name="fk_research_reports_ws_job",
            ondelete="CASCADE",
        ),
        UniqueConstraint("workspace_id", "id", name="uq_research_reports_ws_id"),
        UniqueConstraint("worker_job_id", name="uq_research_reports_job_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    client_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    worker_job_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    topic: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    findings: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    inferences: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    confidence_overall: Mapped[Decimal] = mapped_column(
        Numeric(4, 3), nullable=False, server_default=text("0.500")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class ResearchSource(Base):
    __tablename__ = "research_sources"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "research_report_id"],
            ["research_reports.workspace_id", "research_reports.id"],
            name="fk_research_sources_ws_report",
            ondelete="CASCADE",
        ),
        Index("ix_research_sources_report", "research_report_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    research_report_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    published_date: Mapped[str | None] = mapped_column(Text, nullable=True)
    claim: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[Decimal] = mapped_column(
        Numeric(4, 3), nullable=False, server_default=text("0.500")
    )
    is_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class Project(Base):
    __tablename__ = "projects"
    __table_args__ = (
        CheckConstraint("status IN ('draft', 'active', 'archived')", name="ck_projects_status"),
        ForeignKeyConstraint(
            ["workspace_id", "client_id"],
            ["clients.workspace_id", "clients.id"],
            name="fk_projects_ws_client",
            ondelete="CASCADE",
        ),
        UniqueConstraint("workspace_id", "id", name="uq_projects_ws_id"),
        UniqueConstraint("workspace_id", "slug", name="uq_projects_ws_slug"),
        Index("ix_projects_ws_client", "workspace_id", "client_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    client_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    slug: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'active'"))
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    created_by_user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class Asset(Base):
    __tablename__ = "assets"
    __table_args__ = (
        CheckConstraint(
            "asset_kind IN ('image', 'video', 'audio', 'document')",
            name="ck_assets_kind",
        ),
        CheckConstraint(
            "source_type IN ('upload', 'video_generation', 'brand', 'render')",
            name="ck_assets_source_type",
        ),
        CheckConstraint(
            "status IN ('ready', 'pending', 'deleted')",
            name="ck_assets_status",
        ),
        CheckConstraint("size_bytes >= 0", name="ck_assets_size_bytes"),
        ForeignKeyConstraint(
            ["workspace_id", "client_id"],
            ["clients.workspace_id", "clients.id"],
            name="fk_assets_ws_client",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "project_id"],
            ["projects.workspace_id", "projects.id"],
            name="fk_assets_ws_project",
            ondelete="SET NULL",
        ),
        UniqueConstraint("workspace_id", "id", name="uq_assets_ws_id"),
        UniqueConstraint("storage_bucket", "storage_key", name="uq_assets_bucket_key"),
        Index("ix_assets_ws_client_created", "workspace_id", "client_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    client_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    project_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    asset_kind: Mapped[str] = mapped_column(Text, nullable=False)
    source_type: Mapped[str] = mapped_column(Text, nullable=False)
    filename: Mapped[str] = mapped_column(Text, nullable=False)
    mime_type: Mapped[str] = mapped_column(Text, nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    storage_bucket: Mapped[str] = mapped_column(Text, nullable=False)
    storage_key: Mapped[str] = mapped_column(Text, nullable=False)
    duration_seconds: Mapped[Decimal | None] = mapped_column(Numeric(10, 3), nullable=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sha256: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'ready'"))
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    created_by_user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class VideoProviderModel(Base):
    __tablename__ = "video_provider_models"
    __table_args__ = (
        CheckConstraint(
            "quality_tier IN ('standard', 'high')",
            name="ck_video_provider_models_quality",
        ),
        CheckConstraint("cost_per_second_usd >= 0", name="ck_video_provider_models_cost"),
        UniqueConstraint("provider", "model", name="uq_video_provider_models_provider_model"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[str] = mapped_column(Text, nullable=False)
    modes: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    aspect_ratios: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    durations_seconds: Mapped[list[int]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    resolutions: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    max_reference_images: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    audio_generation: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    webhook_support: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    regions: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    cost_per_second_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), nullable=False, server_default=text("0")
    )
    quality_tier: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'standard'")
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class VideoGenerationJob(Base):
    __tablename__ = "video_generation_jobs"
    __table_args__ = (
        CheckConstraint(
            "mode IN ('text_to_video', 'image_to_video')",
            name="ck_video_generation_jobs_mode",
        ),
        CheckConstraint(
            "status IN ('queued', 'validating', 'submitted', 'processing', "
            "'succeeded', 'failed', 'cancelled')",
            name="ck_video_generation_jobs_status",
        ),
        CheckConstraint(
            "progress_pct BETWEEN 0 AND 100",
            name="ck_video_generation_jobs_progress",
        ),
        CheckConstraint("duration_seconds > 0", name="ck_video_generation_jobs_duration"),
        ForeignKeyConstraint(
            ["workspace_id", "client_id"],
            ["clients.workspace_id", "clients.id"],
            name="fk_video_generation_jobs_ws_client",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "project_id"],
            ["projects.workspace_id", "projects.id"],
            name="fk_video_generation_jobs_ws_project",
            ondelete="SET NULL",
        ),
        UniqueConstraint("workspace_id", "id", name="uq_video_generation_jobs_ws_id"),
        Index("ix_video_generation_jobs_ws_created", "workspace_id", "created_at"),
        Index("ix_video_generation_jobs_ws_status", "workspace_id", "status"),
        Index("ix_video_generation_jobs_provider_job", "provider", "provider_job_id"),
        Index("ix_video_generation_jobs_ws_ai_session", "workspace_id", "ai_session_id"),
        Index("ix_video_generation_jobs_workflow_run_id", "workflow_run_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    client_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    project_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    actor_user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    ai_session_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    ai_turn_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    workflow_run_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    mode: Mapped[str] = mapped_column(Text, nullable=False)
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[str] = mapped_column(Text, nullable=False)
    provider_job_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'queued'"))
    progress_pct: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    idempotency_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    aspect_ratio: Mapped[str] = mapped_column(Text, nullable=False)
    duration_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    resolution: Mapped[str] = mapped_column(Text, nullable=False)
    audio_config: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    brand_constraints: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    provider_preference: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'auto'")
    )
    request_params: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    input_asset_ids: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    output_asset_ids: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    failure_category: Mapped[str | None] = mapped_column(Text, nullable=True)
    provider_error_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    poll_attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    next_poll_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    estimated_cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    actual_cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class VideoProviderEvent(Base):
    __tablename__ = "video_provider_events"
    __table_args__ = (
        CheckConstraint(
            "event_type IN ('state_transition', 'webhook', 'poll', 'cancel', 'error')",
            name="ck_video_provider_events_type",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "video_job_id"],
            ["video_generation_jobs.workspace_id", "video_generation_jobs.id"],
            name="fk_video_provider_events_ws_job",
            ondelete="CASCADE",
        ),
        Index(
            "ix_video_provider_events_ws_job_created", "workspace_id", "video_job_id", "created_at"
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    video_job_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    provider_event_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    event_type: Mapped[str] = mapped_column(Text, nullable=False)
    from_status: Mapped[str | None] = mapped_column(Text, nullable=True)
    to_status: Mapped[str | None] = mapped_column(Text, nullable=True)
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class MediaMetadata(Base):
    __tablename__ = "media_metadata"
    __table_args__ = (
        CheckConstraint("duration_ms IS NULL OR duration_ms >= 0", name="ck_media_meta_duration"),
        CheckConstraint("width IS NULL OR width > 0", name="ck_media_meta_width"),
        CheckConstraint("height IS NULL OR height > 0", name="ck_media_meta_height"),
        ForeignKeyConstraint(
            ["workspace_id", "asset_id"],
            ["assets.workspace_id", "assets.id"],
            name="fk_media_metadata_ws_asset",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "proxy_asset_id"],
            ["assets.workspace_id", "assets.id"],
            name="fk_media_metadata_ws_proxy_asset",
            ondelete="SET NULL",
        ),
        UniqueConstraint("workspace_id", "asset_id", name="uq_media_metadata_ws_asset"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    asset_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    proxy_asset_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    container: Mapped[str | None] = mapped_column(Text, nullable=True)
    video_codec: Mapped[str | None] = mapped_column(Text, nullable=True)
    audio_codec: Mapped[str | None] = mapped_column(Text, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fps: Mapped[Decimal | None] = mapped_column(Numeric(8, 3), nullable=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bitrate_bps: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    has_audio: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    probe_payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class EditingPlan(Base):
    __tablename__ = "editing_plans"
    __table_args__ = (
        CheckConstraint("version_number > 0", name="ck_editing_plans_version"),
        ForeignKeyConstraint(
            ["workspace_id", "client_id"],
            ["clients.workspace_id", "clients.id"],
            name="fk_editing_plans_ws_client",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "project_id"],
            ["projects.workspace_id", "projects.id"],
            name="fk_editing_plans_ws_project",
            ondelete="CASCADE",
        ),
        UniqueConstraint("workspace_id", "id", name="uq_editing_plans_ws_id"),
        UniqueConstraint(
            "workspace_id", "project_id", "version_number", name="uq_editing_plans_project_version"
        ),
        Index("ix_editing_plans_ws_project", "workspace_id", "project_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    client_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    project_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    schema_version: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'1'"))
    plan_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    plan_sha256: Mapped[str] = mapped_column(Text, nullable=False)
    created_by_user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class RenderJob(Base):
    __tablename__ = "render_jobs"
    __table_args__ = (
        CheckConstraint("render_kind IN ('preview', 'final')", name="ck_render_jobs_kind"),
        CheckConstraint(
            "status IN ('queued', 'validating', 'rendering', 'qa_checking', "
            "'succeeded', 'qa_failed', 'failed', 'cancelled')",
            name="ck_render_jobs_status",
        ),
        CheckConstraint("cpu_time_ms >= 0", name="ck_render_jobs_cpu_time"),
        ForeignKeyConstraint(
            ["workspace_id", "client_id"],
            ["clients.workspace_id", "clients.id"],
            name="fk_render_jobs_ws_client",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "project_id"],
            ["projects.workspace_id", "projects.id"],
            name="fk_render_jobs_ws_project",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "editing_plan_id"],
            ["editing_plans.workspace_id", "editing_plans.id"],
            name="fk_render_jobs_ws_plan",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "output_asset_id"],
            ["assets.workspace_id", "assets.id"],
            name="fk_render_jobs_ws_output_asset",
            ondelete="SET NULL",
        ),
        UniqueConstraint("workspace_id", "id", name="uq_render_jobs_ws_id"),
        Index("ix_render_jobs_ws_project_created", "workspace_id", "project_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    client_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    project_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    editing_plan_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    actor_user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    render_kind: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'queued'"))
    idempotency_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    renderer: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'mock'"))
    command_manifest: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    output_asset_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    qa_passed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    qa_report: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cpu_time_ms: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    estimated_cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    error_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class CreativeVersion(Base):
    __tablename__ = "creative_versions"
    __table_args__ = (
        CheckConstraint("render_kind IN ('preview', 'final')", name="ck_creative_versions_kind"),
        CheckConstraint("version_number > 0", name="ck_creative_versions_version"),
        ForeignKeyConstraint(
            ["workspace_id", "client_id"],
            ["clients.workspace_id", "clients.id"],
            name="fk_creative_versions_ws_client",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "project_id"],
            ["projects.workspace_id", "projects.id"],
            name="fk_creative_versions_ws_project",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "editing_plan_id"],
            ["editing_plans.workspace_id", "editing_plans.id"],
            name="fk_creative_versions_ws_plan",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "render_job_id"],
            ["render_jobs.workspace_id", "render_jobs.id"],
            name="fk_creative_versions_ws_render",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "output_asset_id"],
            ["assets.workspace_id", "assets.id"],
            name="fk_creative_versions_ws_asset",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("workspace_id", "id", name="uq_creative_versions_ws_id"),
        UniqueConstraint(
            "workspace_id",
            "project_id",
            "version_number",
            name="uq_creative_versions_project_version",
        ),
        Index("ix_creative_versions_ws_project", "workspace_id", "project_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    client_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    project_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    editing_plan_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    render_job_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    output_asset_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    render_kind: Mapped[str] = mapped_column(Text, nullable=False)
    content_sha256: Mapped[str] = mapped_column(Text, nullable=False)
    qa_passed: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    qa_report: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    is_approved: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    created_by_user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class Approval(Base):
    __tablename__ = "approvals"
    __table_args__ = (
        CheckConstraint(
            "approval_type IN ('strategy', 'creative', 'publishing', "
            "'campaign_execution', 'budget_change')",
            name="ck_approvals_type",
        ),
        CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'revision_requested', 'invalidated')",
            name="ck_approvals_status",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "client_id"],
            ["clients.workspace_id", "clients.id"],
            name="fk_approvals_ws_client",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "project_id"],
            ["projects.workspace_id", "projects.id"],
            name="fk_approvals_ws_project",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "creative_version_id"],
            ["creative_versions.workspace_id", "creative_versions.id"],
            name="fk_approvals_ws_version",
            ondelete="CASCADE",
        ),
        UniqueConstraint("workspace_id", "id", name="uq_approvals_ws_id"),
        Index("ix_approvals_ws_status", "workspace_id", "status"),
        Index("ix_approvals_ws_project", "workspace_id", "project_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    client_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    project_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    creative_version_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    approval_type: Mapped[str] = mapped_column(Text, nullable=False)
    target_type: Mapped[str] = mapped_column(Text, nullable=False)
    target_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    target_version_sha256: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'pending'"))
    requested_by_user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    decided_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    decision_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    invalidated_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    invalidated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class RevisionRequest(Base):
    __tablename__ = "revision_requests"
    __table_args__ = (
        CheckConstraint("timecode_ms IS NULL OR timecode_ms >= 0", name="ck_revisions_timecode"),
        ForeignKeyConstraint(
            ["workspace_id", "client_id"],
            ["clients.workspace_id", "clients.id"],
            name="fk_revision_requests_ws_client",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "project_id"],
            ["projects.workspace_id", "projects.id"],
            name="fk_revision_requests_ws_project",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "creative_version_id"],
            ["creative_versions.workspace_id", "creative_versions.id"],
            name="fk_revision_requests_ws_version",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "approval_id"],
            ["approvals.workspace_id", "approvals.id"],
            name="fk_revision_requests_ws_approval",
            ondelete="SET NULL",
        ),
        Index("ix_revision_requests_ws_project", "workspace_id", "project_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    client_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    project_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    creative_version_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    approval_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    requested_by_user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    notes: Mapped[str] = mapped_column(Text, nullable=False)
    timecode_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    resolved: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class MetaConnection(Base):
    __tablename__ = "meta_connections"
    __table_args__ = (
        CheckConstraint(
            "connection_type IN ('agency_business', 'creator_professional', "
            "'page_only', 'ads_only')",
            name="ck_meta_connections_type",
        ),
        CheckConstraint(
            "status IN ('active', 'reconnect_required', 'revoked', 'disconnected')",
            name="ck_meta_connections_status",
        ),
        CheckConstraint(
            "token_secret_ref LIKE 'secret://%'",
            name="ck_meta_connections_secret_ref_scheme",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "client_id"],
            ["clients.workspace_id", "clients.id"],
            name="fk_meta_connections_ws_client",
            ondelete="CASCADE",
        ),
        UniqueConstraint("workspace_id", "id", name="uq_meta_connections_ws_id"),
        Index("ix_meta_connections_ws_client", "workspace_id", "client_id"),
        Index("ix_meta_connections_ws_status", "workspace_id", "status"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    client_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    connection_type: Mapped[str] = mapped_column(Text, nullable=False)
    meta_business_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    config_id: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    token_secret_ref: Mapped[str] = mapped_column(Text, nullable=False)
    token_type: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'system_user'")
    )
    granted_scopes: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    instagram_account_ids: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    page_ids: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    ad_account_ids: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    capabilities: Mapped[dict[str, bool]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'active'"))
    last_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reconnect_required_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    reconnect_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by_user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class MetaConnectedAsset(Base):
    __tablename__ = "meta_connected_assets"
    __table_args__ = (
        CheckConstraint(
            "asset_type IN ('instagram_professional', 'facebook_page', 'ad_account')",
            name="ck_meta_connected_assets_type",
        ),
        CheckConstraint(
            "instagram_account_type IS NULL OR instagram_account_type IN ('business', 'creator')",
            name="ck_meta_connected_assets_ig_type",
        ),
        CheckConstraint(
            "status IN ('active', 'revoked', 'moved')",
            name="ck_meta_connected_assets_status",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "client_id"],
            ["clients.workspace_id", "clients.id"],
            name="fk_meta_connected_assets_ws_client",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "connection_id"],
            ["meta_connections.workspace_id", "meta_connections.id"],
            name="fk_meta_connected_assets_ws_conn",
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "workspace_id",
            "connection_id",
            "asset_type",
            "external_asset_id",
            name="uq_meta_connected_assets_unique",
        ),
        Index("ix_meta_connected_assets_ws_conn", "workspace_id", "connection_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    client_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    connection_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    asset_type: Mapped[str] = mapped_column(Text, nullable=False)
    external_asset_id: Mapped[str] = mapped_column(Text, nullable=False)
    display_name: Mapped[str] = mapped_column(Text, nullable=False)
    username: Mapped[str | None] = mapped_column(Text, nullable=True)
    instagram_account_type: Mapped[str | None] = mapped_column(Text, nullable=True)
    meta_business_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_selected: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    is_eligible: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'active'"))
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class MetaWebhookEvent(Base):
    __tablename__ = "meta_webhook_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "connection_id"],
            ["meta_connections.workspace_id", "meta_connections.id"],
            name="fk_meta_webhook_events_ws_conn",
            ondelete="SET NULL",
        ),
        Index("ix_meta_webhook_events_ws_created", "workspace_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    connection_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    provider_event_id: Mapped[str] = mapped_column(Text, nullable=False)
    object_type: Mapped[str] = mapped_column(Text, nullable=False)
    event_field: Mapped[str] = mapped_column(Text, nullable=False)
    signature_verified: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class ContentCalendar(Base):
    __tablename__ = "content_calendars"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "client_id"],
            ["clients.workspace_id", "clients.id"],
            name="fk_content_calendars_ws_client",
            ondelete="CASCADE",
        ),
        UniqueConstraint("workspace_id", "id", name="uq_content_calendars_ws_id"),
        Index("ix_content_calendars_ws_client", "workspace_id", "client_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    client_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    timezone: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'UTC'"))
    created_by_user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class ContentItem(Base):
    __tablename__ = "content_items"
    __table_args__ = (
        CheckConstraint(
            "media_type IN ('reels', 'image', 'video', 'carousel', 'story')",
            name="ck_content_items_media_type",
        ),
        CheckConstraint(
            "status IN ('draft', 'scheduled', 'publishing', 'published', 'failed', 'cancelled')",
            name="ck_content_items_status",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "client_id"],
            ["clients.workspace_id", "clients.id"],
            name="fk_content_items_ws_client",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "calendar_id"],
            ["content_calendars.workspace_id", "content_calendars.id"],
            name="fk_content_items_ws_calendar",
            ondelete="SET NULL",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "project_id"],
            ["projects.workspace_id", "projects.id"],
            name="fk_content_items_ws_project",
            ondelete="SET NULL",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "creative_version_id"],
            ["creative_versions.workspace_id", "creative_versions.id"],
            name="fk_content_items_ws_version",
            ondelete="SET NULL",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "meta_connection_id"],
            ["meta_connections.workspace_id", "meta_connections.id"],
            name="fk_content_items_ws_meta_conn",
            ondelete="SET NULL",
        ),
        UniqueConstraint("workspace_id", "id", name="uq_content_items_ws_id"),
        Index("ix_content_items_ws_scheduled", "workspace_id", "scheduled_for"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    client_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    calendar_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    project_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    creative_version_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    meta_connection_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    external_account_id: Mapped[str] = mapped_column(Text, nullable=False)
    media_type: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'reels'"))
    caption: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    is_ai_generated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    carousel_asset_ids: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'draft'"))
    scheduled_for: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by_user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class PublishingJob(Base):
    __tablename__ = "publishing_jobs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'validating', 'container_creating', 'container_ready', "
            "'publishing', 'verifying_remote', 'published', 'failed', 'cancelled')",
            name="ck_publishing_jobs_status",
        ),
        CheckConstraint("attempt_count >= 0", name="ck_publishing_jobs_attempts"),
        ForeignKeyConstraint(
            ["workspace_id", "client_id"],
            ["clients.workspace_id", "clients.id"],
            name="fk_publishing_jobs_ws_client",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "content_item_id"],
            ["content_items.workspace_id", "content_items.id"],
            name="fk_publishing_jobs_ws_content",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "meta_connection_id"],
            ["meta_connections.workspace_id", "meta_connections.id"],
            name="fk_publishing_jobs_ws_conn",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("workspace_id", "id", name="uq_publishing_jobs_ws_id"),
        Index("ix_publishing_jobs_ws_content", "workspace_id", "content_item_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    client_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    content_item_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    meta_connection_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    actor_user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'queued'"))
    idempotency_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    remote_container_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    remote_media_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    is_ai_generated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    account_limit_quota_used: Mapped[int | None] = mapped_column(Integer, nullable=True)
    account_limit_quota_total: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class PublishingResult(Base):
    __tablename__ = "publishing_results"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "client_id"],
            ["clients.workspace_id", "clients.id"],
            name="fk_publishing_results_ws_client",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "publishing_job_id"],
            ["publishing_jobs.workspace_id", "publishing_jobs.id"],
            name="fk_publishing_results_ws_job",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "content_item_id"],
            ["content_items.workspace_id", "content_items.id"],
            name="fk_publishing_results_ws_content",
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "workspace_id",
            "external_account_id",
            "remote_media_id",
            name="uq_publishing_results_remote_media",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    client_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    publishing_job_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    content_item_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    external_account_id: Mapped[str] = mapped_column(Text, nullable=False)
    remote_container_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    remote_media_id: Mapped[str] = mapped_column(Text, nullable=False)
    permalink: Mapped[str | None] = mapped_column(Text, nullable=True)
    verified_via_remote_check: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    raw_response: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    published_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class InsightsSnapshot(Base):
    __tablename__ = "insights_snapshots"
    __table_args__ = (
        CheckConstraint("scope IN ('account', 'media')", name="ck_insights_snapshots_scope"),
        ForeignKeyConstraint(
            ["workspace_id", "client_id"],
            ["clients.workspace_id", "clients.id"],
            name="fk_insights_snapshots_ws_client",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "meta_connection_id"],
            ["meta_connections.workspace_id", "meta_connections.id"],
            name="fk_insights_snapshots_ws_conn",
            ondelete="CASCADE",
        ),
        Index(
            "ix_insights_snapshots_ws_client_captured",
            "workspace_id",
            "client_id",
            "captured_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    client_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    meta_connection_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    external_account_id: Mapped[str] = mapped_column(Text, nullable=False)
    remote_media_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    scope: Mapped[str] = mapped_column(Text, nullable=False)
    period: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'days_28'"))
    impressions: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    reach: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    likes: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    comments: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    saves: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    shares: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    plays: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    follower_count: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    metrics_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class AdAccount(Base):
    __tablename__ = "ad_accounts"
    __table_args__ = (
        CheckConstraint(
            "spend_cap_cents IS NULL OR spend_cap_cents >= 0",
            name="ck_ad_accounts_spend_cap",
        ),
        CheckConstraint("amount_spent_cents >= 0", name="ck_ad_accounts_amount_spent"),
        ForeignKeyConstraint(
            ["workspace_id", "client_id"],
            ["clients.workspace_id", "clients.id"],
            name="fk_ad_accounts_ws_client",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "meta_connection_id"],
            ["meta_connections.workspace_id", "meta_connections.id"],
            name="fk_ad_accounts_ws_conn",
            ondelete="CASCADE",
        ),
        UniqueConstraint("workspace_id", "id", name="uq_ad_accounts_ws_id"),
        UniqueConstraint(
            "workspace_id",
            "external_account_id",
            name="uq_ad_accounts_ws_external",
        ),
        Index("ix_ad_accounts_ws_client", "workspace_id", "client_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    client_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    meta_connection_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    external_account_id: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    currency: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'USD'"))
    timezone_name: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'UTC'"))
    account_status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'active'")
    )
    spend_cap_cents: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    amount_spent_cents: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    pixel_dataset_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class AdCampaignSnapshot(Base):
    __tablename__ = "ad_campaign_snapshots"
    __table_args__ = (
        CheckConstraint(
            "daily_budget_cents IS NULL OR daily_budget_cents >= 0",
            name="ck_ad_campaigns_daily_budget",
        ),
        CheckConstraint(
            "lifetime_budget_cents IS NULL OR lifetime_budget_cents >= 0",
            name="ck_ad_campaigns_lifetime_budget",
        ),
        CheckConstraint("spend_cents >= 0", name="ck_ad_campaigns_spend"),
        ForeignKeyConstraint(
            ["workspace_id", "client_id"],
            ["clients.workspace_id", "clients.id"],
            name="fk_ad_campaigns_ws_client",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "ad_account_id"],
            ["ad_accounts.workspace_id", "ad_accounts.id"],
            name="fk_ad_campaigns_ws_account",
            ondelete="CASCADE",
        ),
        UniqueConstraint("workspace_id", "id", name="uq_ad_campaigns_ws_id"),
        UniqueConstraint(
            "workspace_id",
            "ad_account_id",
            "external_campaign_id",
            name="uq_ad_campaigns_ws_ext",
        ),
        Index("ix_ad_campaigns_ws_account", "workspace_id", "ad_account_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    client_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    ad_account_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    external_campaign_id: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    objective: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'PAUSED'"))
    daily_budget_cents: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    lifetime_budget_cents: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    spend_cents: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    impressions: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    clicks: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    conversions: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    metrics_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class AdSetSnapshot(Base):
    __tablename__ = "ad_set_snapshots"
    __table_args__ = (
        CheckConstraint(
            "daily_budget_cents IS NULL OR daily_budget_cents >= 0",
            name="ck_ad_sets_daily_budget",
        ),
        CheckConstraint("spend_cents >= 0", name="ck_ad_sets_spend"),
        ForeignKeyConstraint(
            ["workspace_id", "client_id"],
            ["clients.workspace_id", "clients.id"],
            name="fk_ad_sets_ws_client",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "ad_account_id"],
            ["ad_accounts.workspace_id", "ad_accounts.id"],
            name="fk_ad_sets_ws_account",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "campaign_snapshot_id"],
            ["ad_campaign_snapshots.workspace_id", "ad_campaign_snapshots.id"],
            name="fk_ad_sets_ws_campaign",
            ondelete="CASCADE",
        ),
        UniqueConstraint("workspace_id", "id", name="uq_ad_sets_ws_id"),
        UniqueConstraint(
            "workspace_id",
            "ad_account_id",
            "external_ad_set_id",
            name="uq_ad_sets_ws_ext",
        ),
        Index("ix_ad_sets_ws_campaign", "workspace_id", "campaign_snapshot_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    client_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    ad_account_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    campaign_snapshot_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    external_ad_set_id: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'PAUSED'"))
    optimization_goal: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'REACH'")
    )
    daily_budget_cents: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    targeting_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    spend_cents: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    impressions: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    clicks: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    metrics_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class AdSnapshot(Base):
    __tablename__ = "ad_snapshots"
    __table_args__ = (
        CheckConstraint("spend_cents >= 0", name="ck_ad_snapshots_spend"),
        ForeignKeyConstraint(
            ["workspace_id", "client_id"],
            ["clients.workspace_id", "clients.id"],
            name="fk_ad_snapshots_ws_client",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "ad_account_id"],
            ["ad_accounts.workspace_id", "ad_accounts.id"],
            name="fk_ad_snapshots_ws_account",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "ad_set_snapshot_id"],
            ["ad_set_snapshots.workspace_id", "ad_set_snapshots.id"],
            name="fk_ad_snapshots_ws_ad_set",
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "workspace_id",
            "ad_account_id",
            "external_ad_id",
            name="uq_ad_snapshots_ws_ext",
        ),
        Index("ix_ad_snapshots_ws_ad_set", "workspace_id", "ad_set_snapshot_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    client_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    ad_account_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    ad_set_snapshot_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    external_ad_id: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'PAUSED'"))
    creative_summary_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    spend_cents: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    impressions: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    clicks: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    metrics_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class AdCampaignDraft(Base):
    __tablename__ = "ad_campaign_drafts"
    __table_args__ = (
        CheckConstraint(
            "status IN ('draft', 'validated', 'pending_approval', 'executed', 'failed')",
            name="ck_ad_drafts_status",
        ),
        CheckConstraint("daily_budget_cents > 0", name="ck_ad_drafts_daily_budget"),
        CheckConstraint("version_number > 0", name="ck_ad_drafts_version"),
        ForeignKeyConstraint(
            ["workspace_id", "client_id"],
            ["clients.workspace_id", "clients.id"],
            name="fk_ad_drafts_ws_client",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "ad_account_id"],
            ["ad_accounts.workspace_id", "ad_accounts.id"],
            name="fk_ad_drafts_ws_account",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "approval_id"],
            ["approvals.workspace_id", "approvals.id"],
            name="fk_ad_drafts_ws_approval",
            ondelete="SET NULL",
        ),
        UniqueConstraint("workspace_id", "id", name="uq_ad_drafts_ws_id"),
        Index("ix_ad_drafts_ws_account", "workspace_id", "ad_account_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    client_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    ad_account_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    created_by_user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    objective: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'draft'"))
    daily_budget_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    targeting_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    creative_refs_json: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    content_hash: Mapped[str] = mapped_column(Text, nullable=False)
    validation_passed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    validation_report: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    approval_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    remote_campaign_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class SecretVault(Base):
    __tablename__ = "secret_vault"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id", name="uq_secret_vault_ws_id"),
        Index("ix_secret_vault_ws", "workspace_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    secret_ref: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    namespace: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'meta'"))
    nonce: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class AiSession(Base):
    __tablename__ = "ai_sessions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('active', 'waiting_approval', 'interrupted', "
            "'completed', 'failed', 'cancelled', 'archived')",
            name="ck_ai_sessions_status",
        ),
        CheckConstraint("last_sequence >= 0", name="ck_ai_sessions_last_sequence"),
        UniqueConstraint("workspace_id", "id", name="uq_ai_sessions_ws_id"),
        ForeignKeyConstraint(
            ["workspace_id", "client_id"],
            ["clients.workspace_id", "clients.id"],
            name="fk_ai_sessions_ws_client",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "project_id"],
            ["projects.workspace_id", "projects.id"],
            name="fk_ai_sessions_ws_project",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "parent_session_id"],
            ["ai_sessions.workspace_id", "ai_sessions.id"],
            name="fk_ai_sessions_ws_parent",
            ondelete="CASCADE",
        ),
        Index("ix_ai_sessions_ws_last_activity", "workspace_id", "last_activity_at"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    client_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    project_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    created_by_user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    parent_session_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'active'"))
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    persona_id: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'musel'"))
    persona_version: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'1.0.0'")
    )
    provider_policy: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    memory_policy: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    last_sequence: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    last_checkpoint_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    active_turn_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    last_activity_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    retention_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class AiTurn(Base):
    __tablename__ = "ai_turns"
    __table_args__ = (
        CheckConstraint("turn_number > 0", name="ck_ai_turns_turn_number"),
        CheckConstraint(
            "status IN ('queued', 'running', 'waiting_approval', "
            "'interrupted', 'succeeded', 'failed', 'cancelled')",
            name="ck_ai_turns_status",
        ),
        CheckConstraint(
            "runtime_kind IN ('muse', 'openai_compatible', 'local', 'other')",
            name="ck_ai_turns_runtime_kind",
        ),
        CheckConstraint("attempt_count >= 0", name="ck_ai_turns_attempt_count"),
        CheckConstraint("max_attempts > 0", name="ck_ai_turns_max_attempts"),
        UniqueConstraint("session_id", "turn_number", name="uq_ai_turns_session_turn_number"),
        UniqueConstraint("workspace_id", "id", name="uq_ai_turns_ws_id"),
        UniqueConstraint("workspace_id", "session_id", "id", name="uq_ai_turns_ws_session_id"),
        ForeignKeyConstraint(
            ["workspace_id", "session_id"],
            ["ai_sessions.workspace_id", "ai_sessions.id"],
            name="fk_ai_turns_ws_session",
            ondelete="CASCADE",
        ),
        Index(
            "uq_ai_turns_ws_idempotency",
            "workspace_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
        Index("ix_ai_turns_ws_status_heartbeat", "workspace_id", "status", "last_heartbeat_at"),
        Index("ix_ai_turns_session_turn_number", "session_id", "turn_number"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    session_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    turn_number: Mapped[int] = mapped_column(Integer, nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    client_message: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    input_blob_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    input_sha256: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'queued'"))
    runtime_kind: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'muse'"))
    provider: Mapped[str | None] = mapped_column(Text, nullable=True)
    model: Mapped[str | None] = mapped_column(Text, nullable=True)
    capability: Mapped[str | None] = mapped_column(Text, nullable=True)
    workflow_run_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("3"))
    stop_requested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    error_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    usage: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class AiMessage(Base):
    __tablename__ = "ai_messages"
    __table_args__ = (
        CheckConstraint("ordinal >= 0", name="ck_ai_messages_ordinal"),
        CheckConstraint(
            "role IN ('system', 'user', 'assistant', 'tool', 'approval', 'artifact')",
            name="ck_ai_messages_role",
        ),
        CheckConstraint(
            "visibility IN ('user', 'operator', 'internal')",
            name="ck_ai_messages_visibility",
        ),
        CheckConstraint(
            "redaction_status IN ('clean', 'redacted', 'pending')",
            name="ck_ai_messages_redaction_status",
        ),
        UniqueConstraint("session_id", "ordinal", name="uq_ai_messages_session_ordinal"),
        ForeignKeyConstraint(
            ["workspace_id", "session_id"],
            ["ai_sessions.workspace_id", "ai_sessions.id"],
            name="fk_ai_messages_ws_session",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "session_id", "turn_id"],
            ["ai_turns.workspace_id", "ai_turns.session_id", "ai_turns.id"],
            name="fk_ai_messages_ws_session_turn",
            ondelete="CASCADE",
        ),
        Index("ix_ai_messages_session_ordinal", "session_id", "ordinal"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    session_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    turn_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    ordinal: Mapped[int] = mapped_column(BigInteger, nullable=False)
    role: Mapped[str] = mapped_column(Text, nullable=False)
    content: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    content_blob_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_sha256: Mapped[str] = mapped_column(Text, nullable=False)
    visibility: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'user'"))
    redaction_status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'clean'")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class AiCheckpoint(Base):
    __tablename__ = "ai_checkpoints"
    __table_args__ = (
        CheckConstraint("sequence >= 0", name="ck_ai_checkpoints_sequence"),
        CheckConstraint(
            "checkpoint_type IN ('turn_start', 'tool_boundary', 'approval_wait', "
            "'compaction', 'turn_complete', 'manual')",
            name="ck_ai_checkpoints_type",
        ),
        UniqueConstraint("session_id", "sequence", name="uq_ai_checkpoints_session_sequence"),
        ForeignKeyConstraint(
            ["workspace_id", "session_id"],
            ["ai_sessions.workspace_id", "ai_sessions.id"],
            name="fk_ai_checkpoints_ws_session",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "session_id", "turn_id"],
            ["ai_turns.workspace_id", "ai_turns.session_id", "ai_turns.id"],
            name="fk_ai_checkpoints_ws_session_turn",
            ondelete="CASCADE",
        ),
        Index("ix_ai_checkpoints_session_sequence", "session_id", "sequence"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    session_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    turn_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    sequence: Mapped[int] = mapped_column(BigInteger, nullable=False)
    checkpoint_type: Mapped[str] = mapped_column(Text, nullable=False)
    state: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    state_blob_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    state_sha256: Mapped[str] = mapped_column(Text, nullable=False)
    context_summary: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    provider_state_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    schema_version: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'1.0.0'")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class AiEvent(Base):
    __tablename__ = "ai_events"
    __table_args__ = (
        CheckConstraint("sequence > 0", name="ck_ai_events_sequence"),
        CheckConstraint(
            "visibility IN ('user', 'operator', 'system')",
            name="ck_ai_events_visibility",
        ),
        CheckConstraint(
            "source IN ('api', 'workflow', 'provider', 'tool', 'approval', 'webhook')",
            name="ck_ai_events_source",
        ),
        UniqueConstraint("session_id", "sequence", name="uq_ai_events_session_sequence"),
        ForeignKeyConstraint(
            ["workspace_id", "session_id"],
            ["ai_sessions.workspace_id", "ai_sessions.id"],
            name="fk_ai_events_ws_session",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "session_id", "turn_id"],
            ["ai_turns.workspace_id", "ai_turns.session_id", "ai_turns.id"],
            name="fk_ai_events_ws_session_turn",
            ondelete="CASCADE",
        ),
        Index("ix_ai_events_session_sequence", "session_id", "sequence"),
        Index("ix_ai_events_ws_created", "workspace_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    session_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    turn_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    sequence: Mapped[int] = mapped_column(BigInteger, nullable=False)
    event_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=False,
        unique=True,
        server_default=text("gen_random_uuid()"),
    )
    event_type: Mapped[str] = mapped_column(Text, nullable=False)
    schema_version: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'1.0.0'")
    )
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    payload_blob_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    payload_sha256: Mapped[str] = mapped_column(Text, nullable=False)
    visibility: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'user'"))
    source: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class AiToolCall(Base):
    __tablename__ = "ai_tool_calls"
    __table_args__ = (
        CheckConstraint(
            "status IN ('requested', 'approved', 'running', 'succeeded', "
            "'failed', 'denied', 'cancelled')",
            name="ck_ai_tool_calls_status",
        ),
        UniqueConstraint("workspace_id", "idempotency_key", name="uq_ai_tool_calls_ws_idempotency"),
        UniqueConstraint("workspace_id", "id", name="uq_ai_tool_calls_ws_id"),
        ForeignKeyConstraint(
            ["workspace_id", "session_id"],
            ["ai_sessions.workspace_id", "ai_sessions.id"],
            name="fk_ai_tool_calls_ws_session",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "session_id", "turn_id"],
            ["ai_turns.workspace_id", "ai_turns.session_id", "ai_turns.id"],
            name="fk_ai_tool_calls_ws_session_turn",
            ondelete="CASCADE",
        ),
        Index("ix_ai_tool_calls_ws_status_created", "workspace_id", "status", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    session_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    turn_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    tool_name: Mapped[str] = mapped_column(Text, nullable=False)
    tool_version: Mapped[str] = mapped_column(Text, nullable=False)
    requested_scope: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    input: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    input_sha256: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'requested'"))
    approval_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    idempotency_key: Mapped[str] = mapped_column(Text, nullable=False)
    result_preview: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    result_blob_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    result_sha256: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class AiApproval(Base):
    __tablename__ = "ai_approvals"
    __table_args__ = (
        CheckConstraint(
            "approval_type IN ('publish', 'message', 'spend', 'account_change', "
            "'external_write', 'sensitive_data')",
            name="ck_ai_approvals_type",
        ),
        CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'expired', 'superseded')",
            name="ck_ai_approvals_status",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "session_id"],
            ["ai_sessions.workspace_id", "ai_sessions.id"],
            name="fk_ai_approvals_ws_session",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "session_id", "turn_id"],
            ["ai_turns.workspace_id", "ai_turns.session_id", "ai_turns.id"],
            name="fk_ai_approvals_ws_session_turn",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "tool_call_id"],
            ["ai_tool_calls.workspace_id", "ai_tool_calls.id"],
            name="fk_ai_approvals_ws_tool_call",
            ondelete="CASCADE",
        ),
        Index(
            "uq_ai_approvals_pending_tool_call",
            "tool_call_id",
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
        Index("ix_ai_approvals_ws_status_expires", "workspace_id", "status", "expires_at"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    session_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    turn_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    tool_call_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    approval_type: Mapped[str] = mapped_column(Text, nullable=False)
    requested_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    required_permission: Mapped[str] = mapped_column(Text, nullable=False)
    scope: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    subject_sha256: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'pending'"))
    reviewed_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    review_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class AiArtifact(Base):
    __tablename__ = "ai_artifacts"
    __table_args__ = (
        CheckConstraint(
            "status IN ('draft', 'validated', 'needs_review', 'approved', 'superseded', 'failed')",
            name="ck_ai_artifacts_status",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "session_id"],
            ["ai_sessions.workspace_id", "ai_sessions.id"],
            name="fk_ai_artifacts_ws_session",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "session_id", "turn_id"],
            ["ai_turns.workspace_id", "ai_turns.session_id", "ai_turns.id"],
            name="fk_ai_artifacts_ws_session_turn",
            ondelete="CASCADE",
        ),
        Index("ix_ai_artifacts_ws_type_created", "workspace_id", "artifact_type", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    session_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    turn_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    artifact_type: Mapped[str] = mapped_column(Text, nullable=False)
    schema_id: Mapped[str] = mapped_column(Text, nullable=False)
    schema_version: Mapped[str] = mapped_column(Text, nullable=False)
    data: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    blob_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_sha256: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'draft'"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    superseded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AiProviderAttempt(Base):
    __tablename__ = "ai_provider_attempts"
    __table_args__ = (
        CheckConstraint("attempt_number > 0", name="ck_ai_provider_attempts_number"),
        CheckConstraint(
            "status IN ('started', 'succeeded', 'retryable_failure', 'fatal_failure', 'cancelled')",
            name="ck_ai_provider_attempts_status",
        ),
        CheckConstraint(
            "latency_ms IS NULL OR latency_ms >= 0",
            name="ck_ai_provider_attempts_latency",
        ),
        UniqueConstraint("turn_id", "attempt_number", name="uq_ai_provider_attempts_turn_number"),
        ForeignKeyConstraint(
            ["workspace_id", "session_id"],
            ["ai_sessions.workspace_id", "ai_sessions.id"],
            name="fk_ai_provider_attempts_ws_session",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "session_id", "turn_id"],
            ["ai_turns.workspace_id", "ai_turns.session_id", "ai_turns.id"],
            name="fk_ai_provider_attempts_ws_session_turn",
            ondelete="CASCADE",
        ),
        Index("ix_ai_provider_attempts_ws_session_turn", "workspace_id", "session_id", "turn_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    workspace_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    session_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    turn_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[str] = mapped_column(Text, nullable=False)
    capability: Mapped[str] = mapped_column(Text, nullable=False)
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'started'"))
    request_sha256: Mapped[str] = mapped_column(Text, nullable=False)
    response_blob_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    usage: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
