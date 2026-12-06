"""Exact-hash, version-bound runtime approval service with RBAC and remote-state verification."""

from __future__ import annotations

import hmac
import threading
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, Protocol, runtime_checkable
from uuid import UUID

from packages.ai_runtime.contracts import AiApprovalRecord
from packages.auth.rbac import require_permission
from packages.shared.enums import (
    AiApprovalStatus,
    AiApprovalType,
    ErrorCode,
    RoleName,
)
from packages.shared.errors import (
    ApprovalRequiredError,
    ConflictError,
    NotFoundError,
    WorkspaceAccessDeniedError,
)
from packages.shared.scrubbing import scrub_secrets, scrub_text


@runtime_checkable
class RemoteStateVerifier(Protocol):
    """Checks remote provider state before retrying or executing external side effects."""

    def verify_remote_effect(
        self, workspace_id: UUID, idempotency_key: str, target: str
    ) -> Literal["confirmed", "not_found", "uncertain"]: ...


class InMemoryRemoteStateVerifier:
    """Thread-safe tenant-scoped remote effect ledger preventing duplicate external writes."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._confirmed: set[tuple[UUID, str, str]] = set()
        self._uncertain: set[tuple[UUID, str, str]] = set()

    def mark_confirmed(self, workspace_id: UUID, idempotency_key: str, target: str) -> None:
        with self._lock:
            self._uncertain.discard((workspace_id, idempotency_key, target))
            self._confirmed.add((workspace_id, idempotency_key, target))

    def mark_uncertain(self, workspace_id: UUID, idempotency_key: str, target: str) -> None:
        with self._lock:
            self._uncertain.add((workspace_id, idempotency_key, target))

    def verify_remote_effect(
        self, workspace_id: UUID, idempotency_key: str, target: str
    ) -> Literal["confirmed", "not_found", "uncertain"]:
        key = (workspace_id, idempotency_key, target)
        with self._lock:
            if key in self._confirmed:
                return "confirmed"
            if key in self._uncertain:
                return "uncertain"
        return "not_found"


@runtime_checkable
class ApprovalStore(Protocol):
    """Persistence protocol for runtime approvals (implemented in-memory and by DB repo)."""

    def save_approval(self, record: AiApprovalRecord) -> AiApprovalRecord: ...

    def get_approval_raw(self, approval_id: UUID) -> AiApprovalRecord | None: ...

    def list_approvals(
        self,
        *,
        workspace_id: UUID,
        session_id: UUID | None = None,
        tool_call_id: UUID | None = None,
        status: AiApprovalStatus | None = None,
    ) -> list[AiApprovalRecord]: ...


class InMemoryApprovalStore:
    """Thread-safe in-memory approval store."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._records: dict[UUID, AiApprovalRecord] = {}

    def save_approval(self, record: AiApprovalRecord) -> AiApprovalRecord:
        with self._lock:
            self._records[record.id] = record
            return record

    def get_approval_raw(self, approval_id: UUID) -> AiApprovalRecord | None:
        with self._lock:
            return self._records.get(approval_id)

    def list_approvals(
        self,
        *,
        workspace_id: UUID,
        session_id: UUID | None = None,
        tool_call_id: UUID | None = None,
        status: AiApprovalStatus | None = None,
    ) -> list[AiApprovalRecord]:
        with self._lock:
            results = [
                rec
                for rec in self._records.values()
                if rec.workspace_id == workspace_id
                and (session_id is None or rec.session_id == session_id)
                and (tool_call_id is None or rec.tool_call_id == tool_call_id)
                and (status is None or rec.status == status)
            ]
            results.sort(key=lambda rec: rec.created_at)
            return results


class ApprovalService:
    """Manages version-bound exact-hash approvals with RBAC, expiry, and invalidation."""

    def __init__(self, store: ApprovalStore | None = None) -> None:
        self._store: ApprovalStore = store or InMemoryApprovalStore()
        self._lock = threading.Lock()

    def request_approval(
        self,
        *,
        workspace_id: UUID,
        session_id: UUID,
        turn_id: UUID,
        tool_call_id: UUID,
        approval_type: AiApprovalType,
        subject_sha256: str,
        requested_by_user_id: UUID | None = None,
        required_permission: str = "ai:approve",
        scope: dict[str, Any] | None = None,
        ttl_seconds: int = 3600,
        now: datetime | None = None,
    ) -> AiApprovalRecord:
        """Create a pending exact-hash approval; enforces a single pending record per tool_call."""
        current_time = now or datetime.now(UTC)
        with self._lock:
            existing_pending = self._store.list_approvals(
                workspace_id=workspace_id,
                tool_call_id=tool_call_id,
                status=AiApprovalStatus.PENDING,
            )
            for pending in existing_pending:
                if current_time >= pending.expires_at:
                    expired = pending.model_copy(update={"status": AiApprovalStatus.EXPIRED})
                    self._store.save_approval(expired)
                else:
                    raise ConflictError(
                        f"A pending approval already exists for tool_call_id '{tool_call_id}'",
                        code=ErrorCode.CONFLICT,
                        details={
                            "tool_call_id": str(tool_call_id),
                            "existing_approval_id": str(pending.id),
                        },
                    )

            scrubbed_scope = scrub_secrets(scope or {})
            safe_scope: dict[str, Any] = scrubbed_scope if isinstance(scrubbed_scope, dict) else {}
            record = AiApprovalRecord(
                workspace_id=workspace_id,
                session_id=session_id,
                turn_id=turn_id,
                tool_call_id=tool_call_id,
                approval_type=approval_type,
                requested_by_user_id=requested_by_user_id,
                required_permission=required_permission,
                scope=safe_scope,
                subject_sha256=subject_sha256,
                status=AiApprovalStatus.PENDING,
                expires_at=current_time + timedelta(seconds=ttl_seconds),
                created_at=current_time,
            )
            return self._store.save_approval(record)

    def get_approval(self, approval_id: UUID, *, workspace_id: UUID) -> AiApprovalRecord:
        """Fetch an approval strictly enforcing workspace isolation."""
        record = self._store.get_approval_raw(approval_id)
        if record is None:
            raise NotFoundError(
                f"Approval '{approval_id}' was not found",
                details={"approval_id": str(approval_id)},
            )
        if record.workspace_id != workspace_id:
            raise WorkspaceAccessDeniedError(
                "Approval does not belong to the active workspace",
                details={"approval_id": str(approval_id)},
            )
        return record

    def list_approvals(
        self,
        *,
        workspace_id: UUID,
        session_id: UUID | None = None,
        status: AiApprovalStatus | None = None,
    ) -> list[AiApprovalRecord]:
        """List approvals within workspace boundaries."""
        return self._store.list_approvals(
            workspace_id=workspace_id,
            session_id=session_id,
            status=status,
        )

    def resolve_approval(
        self,
        approval_id: UUID,
        *,
        workspace_id: UUID,
        reviewer_user_id: UUID,
        reviewer_role: RoleName | str,
        decision: Literal["approved", "rejected"],
        review_notes: str | None = None,
        expected_subject_sha256: str | None = None,
        now: datetime | None = None,
    ) -> AiApprovalRecord:
        """Approve or reject a pending exact-hash approval after RBAC and expiry checks."""
        current_time = now or datetime.now(UTC)
        with self._lock:
            record = self.get_approval(approval_id, workspace_id=workspace_id)
            require_permission(reviewer_role, record.required_permission)

            if record.status == AiApprovalStatus.EXPIRED:
                raise ConflictError(
                    f"Approval '{approval_id}' has expired",
                    code=ErrorCode.AI_APPROVAL_EXPIRED,
                    details={"approval_id": str(approval_id)},
                )
            if record.status != AiApprovalStatus.PENDING:
                raise ConflictError(
                    f"Approval '{approval_id}' cannot be resolved from status "
                    f"'{record.status.value}'",
                    code=ErrorCode.INVALID_STATE_TRANSITION,
                    details={"approval_id": str(approval_id), "status": record.status.value},
                )

            if current_time >= record.expires_at:
                expired = record.model_copy(update={"status": AiApprovalStatus.EXPIRED})
                self._store.save_approval(expired)
                raise ConflictError(
                    f"Approval '{approval_id}' has expired",
                    code=ErrorCode.AI_APPROVAL_EXPIRED,
                    details={"approval_id": str(approval_id)},
                )

            if expected_subject_sha256 is not None and not hmac.compare_digest(
                expected_subject_sha256, record.subject_sha256
            ):
                raise ConflictError(
                    "Approval subject hash mismatch; underlying action changed before decision",
                    code=ErrorCode.AI_APPROVAL_SUBJECT_MISMATCH,
                    details={
                        "approval_id": str(approval_id),
                        "expected_subject_sha256": expected_subject_sha256,
                        "actual_subject_sha256": record.subject_sha256,
                    },
                )

            new_status = (
                AiApprovalStatus.APPROVED if decision == "approved" else AiApprovalStatus.REJECTED
            )
            safe_notes = scrub_text(review_notes) if review_notes is not None else None
            updated = record.model_copy(
                update={
                    "status": new_status,
                    "reviewed_by_user_id": reviewer_user_id,
                    "review_notes": safe_notes,
                    "decided_at": current_time,
                }
            )
            return self._store.save_approval(updated)

    def invalidate_on_subject_change(
        self,
        tool_call_id: UUID,
        *,
        workspace_id: UUID,
        new_subject_sha256: str,
    ) -> AiApprovalRecord | None:
        """Mark existing PENDING or APPROVED record SUPERSEDED if subject hash mutated."""
        with self._lock:
            records = self._store.list_approvals(
                workspace_id=workspace_id,
                tool_call_id=tool_call_id,
            )
            superseded_record: AiApprovalRecord | None = None
            for rec in records:
                if rec.status in {AiApprovalStatus.PENDING, AiApprovalStatus.APPROVED} and (
                    not hmac.compare_digest(rec.subject_sha256, new_subject_sha256)
                ):
                    superseded_record = rec.model_copy(
                        update={"status": AiApprovalStatus.SUPERSEDED}
                    )
                    self._store.save_approval(superseded_record)
            return superseded_record

    def verify_approval_for_execution(
        self,
        approval_id: UUID,
        *,
        workspace_id: UUID,
        current_subject_sha256: str,
        remote_verifier: RemoteStateVerifier | None = None,
        idempotency_key: str | None = None,
        target: str | None = None,
        now: datetime | None = None,
    ) -> AiApprovalRecord:
        """Re-verify APPROVED status, expiry, exact hash, and remote idempotency before write."""
        current_time = now or datetime.now(UTC)
        with self._lock:
            record = self.get_approval(approval_id, workspace_id=workspace_id)

            if record.status == AiApprovalStatus.EXPIRED:
                raise ConflictError(
                    f"Approval '{approval_id}' has expired",
                    code=ErrorCode.AI_APPROVAL_EXPIRED,
                    details={"approval_id": str(approval_id)},
                )
            if record.status == AiApprovalStatus.SUPERSEDED:
                raise ConflictError(
                    f"Approval '{approval_id}' was superseded after subject mutation",
                    code=ErrorCode.APPROVAL_INVALIDATED,
                    details={"approval_id": str(approval_id)},
                )
            if record.status != AiApprovalStatus.APPROVED:
                raise ApprovalRequiredError(
                    f"Approval '{approval_id}' is not approved (status='{record.status.value}')",
                    code=ErrorCode.AI_APPROVAL_REQUIRED,
                    details={"approval_id": str(approval_id), "status": record.status.value},
                )
            if current_time >= record.expires_at:
                expired = record.model_copy(update={"status": AiApprovalStatus.EXPIRED})
                self._store.save_approval(expired)
                raise ConflictError(
                    f"Approval '{approval_id}' has expired",
                    code=ErrorCode.AI_APPROVAL_EXPIRED,
                    details={"approval_id": str(approval_id)},
                )
            if not hmac.compare_digest(record.subject_sha256, current_subject_sha256):
                raise ConflictError(
                    "Approval subject hash does not match payload being executed",
                    code=ErrorCode.AI_APPROVAL_SUBJECT_MISMATCH,
                    details={
                        "approval_id": str(approval_id),
                        "approved_subject_sha256": record.subject_sha256,
                        "current_subject_sha256": current_subject_sha256,
                    },
                )

        if remote_verifier is not None:
            resolved_key = idempotency_key or str(record.tool_call_id)
            resolved_target = target or record.approval_type.value
            remote_status = remote_verifier.verify_remote_effect(
                workspace_id, resolved_key, resolved_target
            )
            if remote_status == "confirmed":
                raise ConflictError(
                    "Remote side effect already confirmed; refusing duplicate external execution",
                    code=ErrorCode.IDEMPOTENCY_CONFLICT,
                    details={
                        "approval_id": str(record.id),
                        "idempotency_key": resolved_key,
                        "target": resolved_target,
                        "remote_state": "confirmed",
                    },
                )
            if remote_status == "uncertain":
                raise ConflictError(
                    "Remote side effect state is uncertain; manual reconciliation required",
                    code=ErrorCode.CONFLICT,
                    details={
                        "approval_id": str(record.id),
                        "idempotency_key": resolved_key,
                        "target": resolved_target,
                        "remote_state": "uncertain",
                    },
                )

        return record
