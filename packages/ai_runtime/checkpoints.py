"""Deterministic resumable checkpoints with secret stripping and SHA-256 integrity verification."""

from __future__ import annotations

import hmac
import threading
from typing import Any, Protocol, runtime_checkable
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from packages.ai_runtime.contracts import (
    CHECKPOINT_SCHEMA_VERSION,
    AiCheckpointRecord,
    compute_sha256,
)
from packages.shared.enums import AiCheckpointType, ErrorCode
from packages.shared.errors import ConflictError, WorkspaceAccessDeniedError
from packages.shared.scrubbing import scrub_secrets, scrub_text


class CheckpointState(BaseModel):
    """Serializable, secret-scrubbed resumable execution snapshot."""

    model_config = ConfigDict(extra="forbid")

    current_plan: list[str] = Field(default_factory=list)
    completed_steps: list[str] = Field(default_factory=list)
    pending_tool_call_ids: list[UUID] = Field(default_factory=list)
    completed_tool_idempotency_keys: list[str] = Field(default_factory=list)
    pending_approval_ids: list[UUID] = Field(default_factory=list)
    artifact_refs: list[UUID] = Field(default_factory=list)
    message_window_start_ordinal: int = Field(default=1, ge=0)
    message_window_end_ordinal: int = Field(default=0, ge=0)
    durable_summary: str | None = None
    provider_state_ref: str | None = None
    retry_counters: dict[str, int] = Field(default_factory=dict)
    policy_snapshot: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("current_plan", "completed_steps", mode="before")
    @classmethod
    def _scrub_string_lists(cls, value: Any) -> list[str]:
        if not value:
            return []
        if isinstance(value, list):
            return [scrub_text(str(item)) for item in value]
        return [scrub_text(str(value))]

    @field_validator("durable_summary", mode="before")
    @classmethod
    def _scrub_summary(cls, value: Any) -> str | None:
        if value is None:
            return None
        return scrub_text(str(value))

    @field_validator("policy_snapshot", "metadata", mode="before")
    @classmethod
    def _scrub_mappings(cls, value: Any) -> dict[str, Any]:
        scrubbed = scrub_secrets(value or {})
        return scrubbed if isinstance(scrubbed, dict) else {}

    def to_scrubbed_dict(self) -> dict[str, Any]:
        """Serialize checkpoint state to a JSON-compatible secret-scrubbed dictionary."""
        raw = self.model_dump(mode="json")
        scrubbed = scrub_secrets(raw)
        return scrubbed if isinstance(scrubbed, dict) else {}


@runtime_checkable
class CheckpointStore(Protocol):
    """Persistence protocol for checkpoints (implemented in-memory and by PostgreSQL repo)."""

    def save_checkpoint(self, record: AiCheckpointRecord) -> AiCheckpointRecord: ...

    def get_latest_checkpoint(
        self, session_id: UUID, *, workspace_id: UUID
    ) -> AiCheckpointRecord | None: ...

    def list_checkpoints(
        self, session_id: UUID, *, workspace_id: UUID, limit: int = 100
    ) -> list[AiCheckpointRecord]: ...

    def get_checkpoint(
        self, checkpoint_id: UUID, *, workspace_id: UUID
    ) -> AiCheckpointRecord | None: ...


class InMemoryCheckpointStore:
    """Thread-safe in-memory checkpoint store enforcing workspace isolation."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._session_owners: dict[UUID, UUID] = {}
        self._by_session: dict[UUID, list[AiCheckpointRecord]] = {}
        self._by_id: dict[UUID, AiCheckpointRecord] = {}

    def save_checkpoint(self, record: AiCheckpointRecord) -> AiCheckpointRecord:
        with self._lock:
            owner = self._session_owners.get(record.session_id)
            if owner is not None and owner != record.workspace_id:
                raise WorkspaceAccessDeniedError(
                    "Checkpoint session belongs to a different workspace",
                    details={"session_id": str(record.session_id)},
                )
            self._session_owners[record.session_id] = record.workspace_id
            existing = self._by_session.setdefault(record.session_id, [])
            for idx, prev in enumerate(existing):
                if prev.sequence == record.sequence:
                    self._by_id.pop(prev.id, None)
                    existing[idx] = record
                    self._by_id[record.id] = record
                    return record
            existing.append(record)
            self._by_id[record.id] = record
            return record

    def get_latest_checkpoint(
        self, session_id: UUID, *, workspace_id: UUID
    ) -> AiCheckpointRecord | None:
        with self._lock:
            owner = self._session_owners.get(session_id)
            if owner is None or owner != workspace_id:
                return None
            records = self._by_session.get(session_id, [])
            if not records:
                return None
            return max(records, key=lambda rec: (rec.sequence, rec.created_at))

    def list_checkpoints(
        self, session_id: UUID, *, workspace_id: UUID, limit: int = 100
    ) -> list[AiCheckpointRecord]:
        with self._lock:
            owner = self._session_owners.get(session_id)
            if owner is None or owner != workspace_id:
                return []
            records = sorted(
                self._by_session.get(session_id, []),
                key=lambda rec: (rec.sequence, rec.created_at),
            )
            return records[: max(0, limit)]

    def get_checkpoint(
        self, checkpoint_id: UUID, *, workspace_id: UUID
    ) -> AiCheckpointRecord | None:
        with self._lock:
            rec = self._by_id.get(checkpoint_id)
            if rec is None or rec.workspace_id != workspace_id:
                return None
            return rec


class CheckpointManager:
    """Creates, persists, retrieves, and verifies integrity of resumable checkpoints."""

    def __init__(self, store: CheckpointStore | None = None) -> None:
        self._store: CheckpointStore = store or InMemoryCheckpointStore()

    def create_checkpoint(
        self,
        *,
        session_id: UUID,
        workspace_id: UUID,
        sequence: int,
        checkpoint_type: AiCheckpointType,
        state: CheckpointState | dict[str, Any],
        turn_id: UUID | None = None,
        context_summary: dict[str, Any] | None = None,
        provider_state_ref: str | None = None,
        state_blob_ref: str | None = None,
    ) -> AiCheckpointRecord:
        """Scrub state, compute SHA-256 integrity digest, and persist checkpoint record."""
        if isinstance(state, CheckpointState):
            state_dict = state.to_scrubbed_dict()
            resolved_provider_ref = provider_state_ref or state.provider_state_ref
        else:
            validated = CheckpointState.model_validate(state)
            state_dict = validated.to_scrubbed_dict()
            resolved_provider_ref = provider_state_ref or validated.provider_state_ref

        scrubbed_summary = scrub_secrets(context_summary or {})
        safe_summary: dict[str, Any] = (
            scrubbed_summary if isinstance(scrubbed_summary, dict) else {}
        )
        state_sha256 = compute_sha256(state_dict)

        record = AiCheckpointRecord(
            session_id=session_id,
            turn_id=turn_id,
            workspace_id=workspace_id,
            sequence=sequence,
            checkpoint_type=checkpoint_type,
            state=state_dict,
            state_blob_ref=state_blob_ref,
            state_sha256=state_sha256,
            context_summary=safe_summary,
            provider_state_ref=resolved_provider_ref,
            schema_version=CHECKPOINT_SCHEMA_VERSION,
        )
        return self._store.save_checkpoint(record)

    def get_latest_checkpoint(
        self, session_id: UUID, *, workspace_id: UUID
    ) -> AiCheckpointRecord | None:
        """Fetch the most recent checkpoint for a workspace-scoped session."""
        return self._store.get_latest_checkpoint(session_id, workspace_id=workspace_id)

    def list_checkpoints(
        self, session_id: UUID, *, workspace_id: UUID, limit: int = 100
    ) -> list[AiCheckpointRecord]:
        """List all checkpoints for a workspace-scoped session in sequence order."""
        return self._store.list_checkpoints(session_id, workspace_id=workspace_id, limit=limit)

    def get_checkpoint(
        self, checkpoint_id: UUID, *, workspace_id: UUID
    ) -> AiCheckpointRecord | None:
        """Fetch a single checkpoint by ID within workspace boundaries."""
        return self._store.get_checkpoint(checkpoint_id, workspace_id=workspace_id)

    @staticmethod
    def verify_checkpoint_integrity(record: AiCheckpointRecord) -> bool:
        """Verify that record.state matches its committed SHA-256 digest."""
        computed = compute_sha256(record.state)
        return hmac.compare_digest(computed, record.state_sha256)

    def restore_state(self, record: AiCheckpointRecord) -> CheckpointState:
        """Verify integrity and hydrate a typed CheckpointState from a persisted record."""
        if not self.verify_checkpoint_integrity(record):
            raise ConflictError(
                "Checkpoint integrity verification failed (SHA-256 mismatch)",
                code=ErrorCode.CONFLICT,
                details={"checkpoint_id": str(record.id)},
            )
        return CheckpointState.model_validate(record.state)
