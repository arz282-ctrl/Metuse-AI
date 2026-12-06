"""Canonical Pydantic v2 contracts for the Metuse AI Durable Runtime.

Defines versioned schemas for sessions, turns, messages, checkpoints, events,
tool calls, approvals, artifacts, provider attempts, blob references, trace
correlation, and context readings — with automatic secret redaction and SHA-256
content hashing.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

from packages.shared.enums import (
    AiApprovalStatus,
    AiApprovalType,
    AiArtifactStatus,
    AiCheckpointType,
    AiErrorClass,
    AiEventSource,
    AiEventType,
    AiMemoryScope,
    AiMessageRole,
    AiProviderAttemptStatus,
    AiRedactionStatus,
    AiRetentionClass,
    AiRuntimeKind,
    AiSessionStatus,
    AiToolCallStatus,
    AiToolScope,
    AiTurnStatus,
    AiVisibility,
)
from packages.shared.scrubbing import scrub_secrets

EVENT_SCHEMA_VERSION = "1.0"
CHECKPOINT_SCHEMA_VERSION = "1.0"


def canonical_json_bytes(data: Any) -> bytes:
    """Serialize arbitrary JSON-compatible data deterministically for hashing."""
    return json.dumps(data, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")


def compute_sha256(data: Any) -> str:
    """Compute a deterministic SHA-256 hex digest over bytes, str, or JSON data."""
    if isinstance(data, bytes):
        raw = data
    elif isinstance(data, str):
        raw = data.encode("utf-8")
    else:
        raw = canonical_json_bytes(data)
    return hashlib.sha256(raw).hexdigest()


# --- Cross-Boundary Reference & Policy Contracts ---


class ExternalRunRef(BaseModel):
    """Reference linking a Metuse turn to an external durable executor run."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    provider: str = Field(min_length=1, max_length=64)
    external_id: str = Field(min_length=1, max_length=256)
    version: str = Field(default="v1", max_length=64)


class TraceContext(BaseModel):
    """Mandatory multi-tenant observability correlation context."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    tenant_id: UUID
    workspace_id: UUID
    client_id: UUID | None = None
    session_id: UUID
    turn_id: UUID | None = None
    run_id: str | None = None
    request_id: UUID = Field(default_factory=uuid4)


class BlobRef(BaseModel):
    """Immutable tenant-scoped private object storage reference."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    bucket: str = Field(min_length=1)
    key: str = Field(min_length=1)
    sha256: str = Field(min_length=64, max_length=64)
    content_type: str = Field(default="application/json")
    size_bytes: int = Field(ge=0)
    retention_class: AiRetentionClass = AiRetentionClass.TRANSIENT_PAYLOAD
    redacted_preview: dict[str, Any] = Field(default_factory=dict)


class ProviderPolicy(BaseModel):
    """Tenant-scoped provider routing, budget, and fallback policy."""

    model_config = ConfigDict(extra="forbid")

    primary_provider: str = Field(default="meta_muse", min_length=1)
    primary_model: str | None = None
    allowed_providers: list[str] = Field(default_factory=lambda: ["meta_muse", "meta_muse_mock"])
    denied_models: list[str] = Field(default_factory=list)
    fallback_providers: list[str] = Field(default_factory=list)
    allow_fallback_on_approved_action: bool = False
    max_attempts: int = Field(default=3, ge=1, le=10)
    timeout_seconds: float = Field(default=30.0, ge=1.0, le=300.0)


class MemoryPolicy(BaseModel):
    """Memory scoping, windowing, and compaction configuration for a session."""

    model_config = ConfigDict(extra="forbid")

    max_context_units: int = Field(default=32_000, ge=1000)
    compaction_threshold_ratio: float = Field(default=0.75, gt=0.1, le=0.95)
    rolling_window_messages: int = Field(default=24, ge=4, le=200)
    allowed_scopes: list[AiMemoryScope] = Field(
        default_factory=lambda: [
            AiMemoryScope.SESSION,
            AiMemoryScope.PROJECT,
            AiMemoryScope.CLIENT,
            AiMemoryScope.BRAND,
        ]
    )
    persist_hidden_cot: Literal[False] = False


class AuthorizationDecision(BaseModel):
    """Metuse-owned authorization decision returned by Authority checks."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    allowed: bool
    reason: str
    model_version: str = "rbac-v1"
    checked_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


# --- Core Durable Runtime Entity Contracts ---


class AiSessionRecord(BaseModel):
    """Durable conversation or task scope (materialized projection of ai_sessions)."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID = Field(default_factory=uuid4)
    workspace_id: UUID
    client_id: UUID | None = None
    project_id: UUID | None = None
    created_by_user_id: UUID
    parent_session_id: UUID | None = None
    status: AiSessionStatus = AiSessionStatus.ACTIVE
    title: str | None = Field(default=None, max_length=240)
    persona_id: str = "musel"
    persona_version: str = "musel.v1"
    provider_policy: ProviderPolicy = Field(default_factory=ProviderPolicy)
    memory_policy: MemoryPolicy = Field(default_factory=MemoryPolicy)
    metadata: dict[str, Any] = Field(default_factory=dict)
    last_sequence: int = Field(default=0, ge=0)
    last_checkpoint_id: UUID | None = None
    active_turn_id: UUID | None = None
    started_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    last_activity_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    completed_at: datetime | None = None
    archived_at: datetime | None = None
    retention_until: datetime | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @field_validator("metadata", mode="before")
    @classmethod
    def _scrub_metadata(cls, value: Any) -> dict[str, Any]:
        scrubbed = scrub_secrets(value or {})
        return scrubbed if isinstance(scrubbed, dict) else {}


class AiTurnRecord(BaseModel):
    """Single user/system request and its durable execution attempt (ai_turns)."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID = Field(default_factory=uuid4)
    session_id: UUID
    workspace_id: UUID
    turn_number: int = Field(ge=1)
    idempotency_key: str | None = None
    client_message: dict[str, Any] = Field(default_factory=dict)
    input_blob_ref: str | None = None
    input_sha256: str = Field(min_length=64, max_length=64)
    status: AiTurnStatus = AiTurnStatus.QUEUED
    runtime_kind: AiRuntimeKind = AiRuntimeKind.MUSE
    provider: str | None = None
    model: str | None = None
    capability: str | None = None
    workflow_run_id: str | None = None
    attempt_count: int = Field(default=0, ge=0)
    max_attempts: int = Field(default=3, ge=1)
    stop_requested_at: datetime | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    last_heartbeat_at: datetime | None = None
    error_code: str | None = None
    error_summary: str | None = None
    usage: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @field_validator("client_message", "usage", mode="before")
    @classmethod
    def _scrub_dicts(cls, value: Any) -> dict[str, Any]:
        scrubbed = scrub_secrets(value or {})
        return scrubbed if isinstance(scrubbed, dict) else {}


class AiMessageRecord(BaseModel):
    """Normalized conversational/artifact context message (ai_messages)."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID = Field(default_factory=uuid4)
    session_id: UUID
    turn_id: UUID | None = None
    workspace_id: UUID
    ordinal: int = Field(ge=1)
    role: AiMessageRole
    content: dict[str, Any] = Field(default_factory=dict)
    content_blob_ref: str | None = None
    content_sha256: str = Field(min_length=64, max_length=64)
    visibility: AiVisibility = AiVisibility.USER
    redaction_status: AiRedactionStatus = AiRedactionStatus.CLEAN
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @field_validator("content", mode="before")
    @classmethod
    def _scrub_content(cls, value: Any) -> dict[str, Any]:
        scrubbed = scrub_secrets(value or {})
        return scrubbed if isinstance(scrubbed, dict) else {}


class AiCheckpointRecord(BaseModel):
    """Deterministic resumable snapshot (ai_checkpoints); never stores raw credentials."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID = Field(default_factory=uuid4)
    session_id: UUID
    turn_id: UUID | None = None
    workspace_id: UUID
    sequence: int = Field(ge=0)
    checkpoint_type: AiCheckpointType
    state: dict[str, Any] = Field(default_factory=dict)
    state_blob_ref: str | None = None
    state_sha256: str = Field(min_length=64, max_length=64)
    context_summary: dict[str, Any] = Field(default_factory=dict)
    provider_state_ref: str | None = None
    schema_version: str = CHECKPOINT_SCHEMA_VERSION
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @field_validator("state", "context_summary", mode="before")
    @classmethod
    def _scrub_state(cls, value: Any) -> dict[str, Any]:
        scrubbed = scrub_secrets(value or {})
        return scrubbed if isinstance(scrubbed, dict) else {}


class AiEventRecord(BaseModel):
    """Append-only durable product event for replay and SSE streaming (ai_events)."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID = Field(default_factory=uuid4)
    session_id: UUID
    turn_id: UUID | None = None
    workspace_id: UUID
    sequence: int = Field(ge=1)
    event_id: UUID = Field(default_factory=uuid4)
    event_type: AiEventType
    schema_version: str = EVENT_SCHEMA_VERSION
    payload: dict[str, Any] = Field(default_factory=dict)
    payload_blob_ref: str | None = None
    payload_sha256: str = Field(min_length=64, max_length=64)
    visibility: AiVisibility = AiVisibility.USER
    source: AiEventSource = AiEventSource.WORKFLOW
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @field_validator("payload", mode="before")
    @classmethod
    def _scrub_payload(cls, value: Any) -> dict[str, Any]:
        scrubbed = scrub_secrets(value or {})
        return scrubbed if isinstance(scrubbed, dict) else {}


class AiToolCallRecord(BaseModel):
    """Authorization and execution record for every tool call (ai_tool_calls)."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID = Field(default_factory=uuid4)
    session_id: UUID
    turn_id: UUID
    workspace_id: UUID
    tool_name: str = Field(min_length=1)
    tool_version: str = Field(default="1.0.0")
    requested_scope: list[str] = Field(default_factory=list)
    input: dict[str, Any] = Field(default_factory=dict)
    input_sha256: str = Field(min_length=64, max_length=64)
    status: AiToolCallStatus = AiToolCallStatus.REQUESTED
    approval_id: UUID | None = None
    idempotency_key: str = Field(min_length=1)
    result_preview: dict[str, Any] | None = None
    result_blob_ref: str | None = None
    result_sha256: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @field_validator("input", "result_preview", mode="before")
    @classmethod
    def _scrub_io(cls, value: Any) -> dict[str, Any] | None:
        if value is None:
            return None
        scrubbed = scrub_secrets(value)
        return scrubbed if isinstance(scrubbed, dict) else {}


class AiApprovalRecord(BaseModel):
    """Exact subject-hash version-bound approval for consequential actions (ai_approvals)."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID = Field(default_factory=uuid4)
    workspace_id: UUID
    session_id: UUID
    turn_id: UUID
    tool_call_id: UUID
    approval_type: AiApprovalType
    requested_by_user_id: UUID | None = None
    required_permission: str = "ai:approve"
    scope: dict[str, Any] = Field(default_factory=dict)
    subject_sha256: str = Field(min_length=64, max_length=64)
    status: AiApprovalStatus = AiApprovalStatus.PENDING
    reviewed_by_user_id: UUID | None = None
    review_notes: str | None = None
    expires_at: datetime
    decided_at: datetime | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class AiArtifactRecord(BaseModel):
    """Typed output artifact passed between parent and child workflows (ai_artifacts)."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID = Field(default_factory=uuid4)
    workspace_id: UUID
    session_id: UUID
    turn_id: UUID
    artifact_type: str = Field(min_length=1)
    schema_id: str = Field(min_length=1)
    schema_version: str = Field(default="v1")
    data: dict[str, Any] | None = None
    blob_ref: str | None = None
    content_sha256: str = Field(min_length=64, max_length=64)
    status: AiArtifactStatus = AiArtifactStatus.DRAFT
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    superseded_at: datetime | None = None

    @field_validator("data", mode="before")
    @classmethod
    def _scrub_data(cls, value: Any) -> dict[str, Any] | None:
        if value is None:
            return None
        scrubbed = scrub_secrets(value)
        return scrubbed if isinstance(scrubbed, dict) else {}


class AiProviderAttemptRecord(BaseModel):
    """Provider invocation / retry attempt ledger record (ai_provider_attempts)."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID = Field(default_factory=uuid4)
    workspace_id: UUID
    session_id: UUID
    turn_id: UUID
    provider: str
    model: str
    capability: str
    attempt_number: int = Field(ge=1)
    status: AiProviderAttemptStatus = AiProviderAttemptStatus.STARTED
    request_sha256: str = Field(min_length=64, max_length=64)
    response_blob_ref: str | None = None
    usage: dict[str, Any] = Field(default_factory=dict)
    latency_ms: int | None = None
    error_code: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    completed_at: datetime | None = None


# --- Tool & Provider SPI Contracts ---


class ApprovalRequirement(BaseModel):
    """Policy declaring whether a tool invocation requires human approval."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    required: bool = False
    approval_type: AiApprovalType | None = None
    required_permission: str = "ai:approve"
    ttl_seconds: int = Field(default=3600, ge=60, le=86400 * 7)
    requires_remote_verification: bool = False


class ToolManifest(BaseModel):
    """Signed allowlist specification for a runtime tool."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    tool_name: str = Field(min_length=1, max_length=120)
    tool_version: str = Field(default="1.0.0", min_length=1, max_length=32)
    description: str = Field(min_length=1, max_length=500)
    required_scopes: tuple[AiToolScope, ...] = Field(default_factory=tuple)
    input_json_schema: dict[str, Any] = Field(default_factory=dict)
    output_json_schema: dict[str, Any] = Field(default_factory=dict)
    timeout_seconds: float = Field(default=30.0, ge=1.0, le=300.0)
    max_output_bytes: int = Field(default=65_536, ge=256, le=1_048_576)
    approval: ApprovalRequirement = Field(default_factory=ApprovalRequirement)
    allowlist_state: Literal["disabled", "internal", "pilot", "approved", "revoked"] = "approved"


class ToolInvocation(BaseModel):
    """Validated request to execute an allowlisted tool."""

    model_config = ConfigDict(extra="forbid")

    tool_name: str = Field(min_length=1)
    arguments: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str = Field(min_length=1, max_length=200)
    workspace_id: UUID
    client_id: UUID | None = None
    session_id: UUID
    turn_id: UUID
    actor_user_id: UUID
    granted_scopes: list[AiToolScope] = Field(default_factory=list)


class ToolDecision(BaseModel):
    """Policy evaluation outcome before a tool runs."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    allowed: bool
    requires_approval: bool = False
    reason: str
    subject_sha256: str | None = None
    approval_requirement: ApprovalRequirement | None = None


class ProviderRequest(BaseModel):
    """Normalized request passed through ProviderRouter / ProviderAdapter."""

    model_config = ConfigDict(extra="forbid")

    trace: TraceContext
    capability: str
    system_policy: str
    user_prompt: str
    output_schema_id: str
    prompt_version: str = "v1"
    temperature: float = Field(default=0.2, ge=0.0, le=2.0)
    policy: ProviderPolicy = Field(default_factory=ProviderPolicy)
    is_approved_external_action: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict)


class ProviderResult(BaseModel):
    """Normalized response returned by a ProviderAdapter."""

    model_config = ConfigDict(extra="forbid")

    provider: str
    model: str
    capability: str
    content_json: dict[str, Any]
    input_units: int = Field(ge=0)
    output_units: int = Field(ge=0)
    estimated_cost_usd: Decimal = Field(default=Decimal("0"))
    latency_ms: int = Field(ge=0)
    prompt_version: str = "v1"
    schema_version: str = "v1"
    provider_state_ref: str | None = None


class ProviderErrorInfo(BaseModel):
    """Classified provider error with retry/fallback decision metadata."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    error_class: AiErrorClass
    error_code: str
    message: str
    http_status: int | None = None
    retry_after_seconds: float | None = None
    fallback_eligible: bool = False


class ContextReading(BaseModel):
    """Context-window usage, headroom, and compaction status for a session."""

    model_config = ConfigDict(extra="forbid")

    session_id: UUID
    workspace_id: UUID
    message_count: int = Field(ge=0)
    window_message_count: int = Field(ge=0)
    total_input_units: int = Field(ge=0)
    total_output_units: int = Field(ge=0)
    total_tool_units: int = Field(ge=0)
    max_context_units: int = Field(ge=1)
    headroom_units: int = Field(ge=0)
    utilization_ratio: float = Field(ge=0.0, le=1.0)
    compaction_recommended: bool = False
    has_durable_summary: bool = False
    memory_scopes: list[AiMemoryScope] = Field(default_factory=list)
    last_compaction_sequence: int | None = None


class SessionProjection(BaseModel):
    """Deterministic session state reconstructed strictly from append-only events."""

    model_config = ConfigDict(extra="forbid")

    session_id: UUID
    workspace_id: UUID
    status: AiSessionStatus
    last_sequence: int = Field(ge=0)
    active_turn_id: UUID | None = None
    last_checkpoint_id: UUID | None = None
    turn_count: int = Field(ge=0)
    pending_approval_ids: list[UUID] = Field(default_factory=list)
    artifact_ids: list[UUID] = Field(default_factory=list)
    total_input_units: int = Field(default=0, ge=0)
    total_output_units: int = Field(default=0, ge=0)
    total_estimated_cost_usd: Decimal = Field(default=Decimal("0"))
