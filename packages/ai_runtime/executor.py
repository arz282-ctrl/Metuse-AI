"""Durable turn executor, approval pause/resume, crash recovery, and stale-turn watchdog."""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal, Protocol, runtime_checkable
from uuid import UUID, uuid4

import httpx
from pydantic import BaseModel, ConfigDict, Field

from packages.ai_runtime.approvals import (
    ApprovalService,
    InMemoryRemoteStateVerifier,
    RemoteStateVerifier,
)
from packages.ai_runtime.checkpoints import CheckpointManager, CheckpointState
from packages.ai_runtime.context import ContextManager, sanitize_untrusted_input
from packages.ai_runtime.contracts import (
    AiApprovalRecord,
    AiArtifactRecord,
    AiCheckpointRecord,
    AiEventRecord,
    AiToolCallRecord,
    AiTurnRecord,
    MemoryPolicy,
    SessionProjection,
    ToolInvocation,
    compute_sha256,
)
from packages.ai_runtime.events import (
    EventStore,
    InMemoryEventStore,
    rebuild_session_projection,
)
from packages.ai_runtime.observability import (
    InMemoryObservabilitySink,
    ObservabilitySink,
    TraceSpan,
)
from packages.ai_runtime.tools import ToolRegistry, register_default_metuse_tools
from packages.shared.enums import (
    AiApprovalStatus,
    AiApprovalType,
    AiArtifactStatus,
    AiCheckpointType,
    AiEventSource,
    AiEventType,
    AiMessageRole,
    AiRuntimeKind,
    AiToolCallStatus,
    AiToolScope,
    AiTurnStatus,
    AiVisibility,
    ErrorCode,
    RoleName,
)
from packages.shared.errors import (
    ConflictError,
    ExternalServiceError,
    NotFoundError,
    PermissionDeniedError,
    SchemaInvalidRuntimeError,
    ServiceUnavailableError,
    WorkspaceAccessDeniedError,
)
from packages.shared.scrubbing import scrub_secrets


class TurnToolRequest(BaseModel):
    """Single allowlisted tool invocation requested as part of a durable turn."""

    model_config = ConfigDict(extra="forbid")

    tool_name: str = Field(min_length=1)
    arguments: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str = Field(min_length=1, max_length=200)
    granted_scopes: list[AiToolScope] = Field(default_factory=list)
    target: str | None = None


class StartTurnRequest(BaseModel):
    """Canonical request to enqueue and execute a durable AI turn."""

    model_config = ConfigDict(extra="forbid")

    session_id: UUID
    workspace_id: UUID
    tenant_id: UUID | None = None
    client_id: UUID | None = None
    actor_user_id: UUID
    idempotency_key: str = Field(min_length=1, max_length=200)
    user_message: str = Field(min_length=1)
    tool_requests: list[TurnToolRequest] = Field(default_factory=list)
    runtime_kind: AiRuntimeKind = AiRuntimeKind.LOCAL
    provider: str = "meta_muse_mock"
    model: str = "muse-mock-v1"
    capability: str = "reasoning_structured_output"
    memory_policy: MemoryPolicy = Field(default_factory=MemoryPolicy)
    metadata: dict[str, Any] = Field(default_factory=dict)


class TurnExecutionResult(BaseModel):
    """Snapshot returned after starting, resuming, retrying, or resolving a durable turn."""

    model_config = ConfigDict(extra="forbid")

    turn: AiTurnRecord
    projection: SessionProjection
    events: list[AiEventRecord] = Field(default_factory=list)
    tool_calls: list[AiToolCallRecord] = Field(default_factory=list)
    pending_approval: AiApprovalRecord | None = None
    artifacts: list[AiArtifactRecord] = Field(default_factory=list)
    checkpoint: AiCheckpointRecord | None = None


@runtime_checkable
class DurableRunExecutor(Protocol):
    """Durable execution engine protocol implemented by LocalDurableExecutor and Vercel bridge."""

    def start_turn(self, request: StartTurnRequest) -> TurnExecutionResult: ...

    def resume_session(
        self,
        session_id: UUID,
        *,
        workspace_id: UUID,
        actor_user_id: UUID | None = None,
    ) -> TurnExecutionResult: ...

    def interrupt_turn(
        self,
        session_id: UUID,
        turn_id: UUID,
        *,
        workspace_id: UUID,
        reason: str = "interrupted",
    ) -> AiTurnRecord: ...

    def cancel_turn(
        self,
        session_id: UUID,
        turn_id: UUID,
        *,
        workspace_id: UUID,
        reason: str = "cancelled_by_user",
    ) -> AiTurnRecord: ...

    def retry_turn(
        self,
        session_id: UUID,
        turn_id: UUID,
        *,
        workspace_id: UUID,
    ) -> TurnExecutionResult: ...

    def resolve_approval_and_resume(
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
    ) -> TurnExecutionResult: ...

    def replay_events(
        self,
        session_id: UUID,
        *,
        workspace_id: UUID,
        after_sequence: int = 0,
        visibility: AiVisibility | None = None,
        limit: int = 500,
    ) -> list[AiEventRecord]: ...

    def scan_stale_turns(
        self,
        *,
        now: datetime | None = None,
        heartbeat_timeout_seconds: int = 120,
        workspace_id: UUID | None = None,
    ) -> list[AiTurnRecord]: ...


ResponseGenerator = Callable[
    [StartTurnRequest, list[AiToolCallRecord]],
    tuple[str, dict[str, Any], dict[str, Any]],
]
PostToolHook = Callable[[int, AiToolCallRecord], None]


class LocalDurableExecutor:
    """In-process durable turn orchestrator with checkpoints, approvals, and crash recovery."""

    def __init__(
        self,
        *,
        event_store: EventStore | None = None,
        checkpoint_manager: CheckpointManager | None = None,
        tool_registry: ToolRegistry | None = None,
        approval_service: ApprovalService | None = None,
        context_manager: ContextManager | None = None,
        observability_sink: ObservabilitySink | None = None,
        remote_verifier: RemoteStateVerifier | None = None,
        response_generator: ResponseGenerator | None = None,
        post_tool_hook: PostToolHook | None = None,
    ) -> None:
        self.event_store: EventStore = event_store or InMemoryEventStore()
        self.checkpoint_manager: CheckpointManager = checkpoint_manager or CheckpointManager()
        if tool_registry is None:
            registry = ToolRegistry()
            register_default_metuse_tools(registry)
            self.tool_registry = registry
        else:
            self.tool_registry = tool_registry
        self.approval_service: ApprovalService = approval_service or ApprovalService()
        self.context_manager: ContextManager = context_manager or ContextManager()
        self.observability_sink: ObservabilitySink = (
            observability_sink or InMemoryObservabilitySink()
        )
        self.remote_verifier = remote_verifier
        self._response_generator = response_generator
        self._post_tool_hook = post_tool_hook

        self._lock = threading.Lock()
        self._turns: dict[UUID, AiTurnRecord] = {}
        self._turn_requests: dict[UUID, StartTurnRequest] = {}
        self._session_turns: dict[UUID, list[UUID]] = {}
        self._idempotency_turns: dict[tuple[UUID, str], UUID] = {}
        self._turn_tool_calls: dict[UUID, list[AiToolCallRecord]] = {}
        self._turn_artifacts: dict[UUID, list[AiArtifactRecord]] = {}
        self._turn_pending_approvals: dict[UUID, AiApprovalRecord | None] = {}
        self._approval_to_tool_key: dict[UUID, str] = {}
        self._turn_approved_by_key: dict[tuple[UUID, str], AiApprovalRecord] = {}

    def _compute_request_sha256(self, request: StartTurnRequest) -> str:
        return compute_sha256(
            {
                "session_id": str(request.session_id),
                "workspace_id": str(request.workspace_id),
                "user_message": request.user_message,
                "tool_requests": [req.model_dump(mode="json") for req in request.tool_requests],
                "provider": request.provider,
                "model": request.model,
                "capability": request.capability,
            }
        )

    def _build_result(self, turn_id: UUID, *, workspace_id: UUID) -> TurnExecutionResult:
        with self._lock:
            turn = self._turns[turn_id]
            tool_calls = list(self._turn_tool_calls.get(turn_id, []))
            artifacts = list(self._turn_artifacts.get(turn_id, []))
            pending_approval = self._turn_pending_approvals.get(turn_id)

        all_events = self.event_store.list_events(
            turn.session_id,
            workspace_id=workspace_id,
            after_sequence=0,
            limit=10_000,
        )
        projection = rebuild_session_projection(turn.session_id, workspace_id, all_events)
        checkpoint = self.checkpoint_manager.get_latest_checkpoint(
            turn.session_id, workspace_id=workspace_id
        )
        return TurnExecutionResult(
            turn=turn,
            projection=projection,
            events=all_events,
            tool_calls=tool_calls,
            pending_approval=pending_approval,
            artifacts=artifacts,
            checkpoint=checkpoint,
        )

    def _get_turn_scoped(self, turn_id: UUID, *, workspace_id: UUID) -> AiTurnRecord:
        with self._lock:
            turn = self._turns.get(turn_id)
        if turn is None:
            raise NotFoundError(f"Turn '{turn_id}' was not found")
        if turn.workspace_id != workspace_id:
            raise WorkspaceAccessDeniedError("Turn does not belong to the active workspace")
        return turn

    def _save_turn(self, turn: AiTurnRecord) -> AiTurnRecord:
        with self._lock:
            self._turns[turn.id] = turn
        return turn

    def list_session_turns(self, session_id: UUID, *, workspace_id: UUID) -> list[AiTurnRecord]:
        """Return ordered turn records belonging to a workspace-scoped session."""
        with self._lock:
            turn_ids = list(self._session_turns.get(session_id, []))
            return [
                self._turns[tid]
                for tid in turn_ids
                if tid in self._turns and self._turns[tid].workspace_id == workspace_id
            ]

    def get_turn_tool_calls(self, turn_id: UUID, *, workspace_id: UUID) -> list[AiToolCallRecord]:
        """Return tool call records produced by a turn within the workspace."""
        self._get_turn_scoped(turn_id, workspace_id=workspace_id)
        with self._lock:
            return list(self._turn_tool_calls.get(turn_id, []))

    def get_turn_artifacts(self, turn_id: UUID, *, workspace_id: UUID) -> list[AiArtifactRecord]:
        """Return artifact records produced by a turn within the workspace."""
        self._get_turn_scoped(turn_id, workspace_id=workspace_id)
        with self._lock:
            return list(self._turn_artifacts.get(turn_id, []))

    def get_idempotent_turn(
        self, workspace_id: UUID, idempotency_key: str, *, expected_input_sha256: str
    ) -> AiTurnRecord | None:
        """Look up an existing idempotent turn or raise IDEMPOTENCY_CONFLICT on hash drift."""
        with self._lock:
            existing_id = self._idempotency_turns.get((workspace_id, idempotency_key))
            if existing_id is None:
                return None
            existing_turn = self._turns[existing_id]
        if existing_turn.input_sha256 != expected_input_sha256:
            raise ConflictError(
                f"Idempotency key '{idempotency_key}' was already used with different input",
                code=ErrorCode.IDEMPOTENCY_CONFLICT,
                details={"idempotency_key": idempotency_key},
            )
        return existing_turn

    def record_external_turn(
        self,
        turn: AiTurnRecord,
        *,
        artifacts: list[AiArtifactRecord] | None = None,
        idempotency_key: str | None = None,
    ) -> AiTurnRecord:
        """Persist a specialist/external turn and its artifacts into session state."""
        with self._lock:
            self._turns[turn.id] = turn
            session_list = self._session_turns.setdefault(turn.session_id, [])
            if turn.id not in session_list:
                session_list.append(turn.id)
            if idempotency_key:
                self._idempotency_turns[(turn.workspace_id, idempotency_key)] = turn.id
            self._turn_tool_calls.setdefault(turn.id, [])
            self._turn_artifacts[turn.id] = list(artifacts or [])
            self._turn_pending_approvals.setdefault(turn.id, None)
        return turn

    def cancel_tool_call(
        self,
        tool_call_id: UUID,
        *,
        workspace_id: UUID,
        reason: str = "cancelled_by_operator",
    ) -> AiToolCallRecord:
        """Cancel a non-succeeded or approval-waiting tool call and emit cancellation event."""
        now = datetime.now(UTC)
        # 1. Check pending approval-waiting tool calls first
        with self._lock:
            pending_match: tuple[UUID, AiApprovalRecord] | None = None
            for tid, pending in self._turn_pending_approvals.items():
                if pending is not None and pending.tool_call_id == tool_call_id:
                    pending_match = (tid, pending)
                    break

        if pending_match is not None:
            tid, pending = pending_match
            if pending.workspace_id != workspace_id:
                raise WorkspaceAccessDeniedError("Tool call does not belong to active workspace")
            tool_name = str(pending.scope.get("tool_name") or "unknown_tool")
            idem = str(pending.scope.get("idempotency_key") or f"cancel-{tool_call_id}")
            cancelled_rec = AiToolCallRecord(
                id=tool_call_id,
                session_id=pending.session_id,
                turn_id=tid,
                workspace_id=workspace_id,
                tool_name=tool_name,
                input={},
                input_sha256=pending.subject_sha256,
                status=AiToolCallStatus.CANCELLED,
                approval_id=pending.id,
                idempotency_key=idem,
                result_preview={"cancelled": True, "reason": reason},
                completed_at=now,
            )
            with self._lock:
                self._turn_pending_approvals[tid] = None
                self._turn_tool_calls.setdefault(tid, []).append(cancelled_rec)
                if tid in self._turns:
                    self._turns[tid] = self._turns[tid].model_copy(
                        update={
                            "status": AiTurnStatus.CANCELLED,
                            "completed_at": now,
                            "error_code": ErrorCode.AI_TURN_CANCELLED.value,
                            "error_summary": reason,
                            "updated_at": now,
                        }
                    )
            self.event_store.append_event(
                pending.session_id,
                workspace_id=workspace_id,
                turn_id=tid,
                event_type=AiEventType.TOOL_COMPLETED,
                payload={
                    "tool_call_id": str(tool_call_id),
                    "tool_name": tool_name,
                    "status": AiToolCallStatus.CANCELLED.value,
                    "reason": reason,
                },
                source=AiEventSource.API,
            )
            return cancelled_rec

        # 2. Check recorded turn tool calls
        with self._lock:
            for tid, calls in self._turn_tool_calls.items():
                for idx, call in enumerate(calls):
                    if call.id == tool_call_id:
                        if call.workspace_id != workspace_id:
                            raise WorkspaceAccessDeniedError(
                                "Tool call does not belong to active workspace"
                            )
                        if call.status == AiToolCallStatus.SUCCEEDED:
                            raise ConflictError(
                                "Completed tool call cannot be cancelled",
                                code=ErrorCode.INVALID_STATE_TRANSITION,
                            )
                        updated_call = call.model_copy(
                            update={
                                "status": AiToolCallStatus.CANCELLED,
                                "completed_at": now,
                                "result_preview": {"cancelled": True, "reason": reason},
                            }
                        )
                        calls[idx] = updated_call
                        self.event_store.append_event(
                            call.session_id,
                            workspace_id=workspace_id,
                            turn_id=tid,
                            event_type=AiEventType.TOOL_COMPLETED,
                            payload={
                                "tool_call_id": str(tool_call_id),
                                "tool_name": call.tool_name,
                                "status": AiToolCallStatus.CANCELLED.value,
                                "reason": reason,
                            },
                            source=AiEventSource.API,
                        )
                        return updated_call

        raise NotFoundError(f"Tool call '{tool_call_id}' not found")

    def start_turn(self, request: StartTurnRequest) -> TurnExecutionResult:
        """Create an idempotent turn, commit turn_queued before execution, and run durable steps."""
        input_sha256 = self._compute_request_sha256(request)
        idem_key = (request.workspace_id, request.idempotency_key)

        cached_turn_id: UUID | None = None
        sanitized_prompt, injection_findings = sanitize_untrusted_input(request.user_message)
        with self._lock:
            existing_turn_id = self._idempotency_turns.get(idem_key)
            if existing_turn_id is not None:
                existing_turn = self._turns[existing_turn_id]
                if existing_turn.input_sha256 != input_sha256:
                    raise ConflictError(
                        f"Idempotency key '{request.idempotency_key}' was already used with "
                        "different turn input",
                        code=ErrorCode.IDEMPOTENCY_CONFLICT,
                        details={"idempotency_key": request.idempotency_key},
                    )
                cached_turn_id = existing_turn_id
            else:
                turn_number = len(self._session_turns.get(request.session_id, [])) + 1
                now = datetime.now(UTC)
                turn = AiTurnRecord(
                    session_id=request.session_id,
                    workspace_id=request.workspace_id,
                    turn_number=turn_number,
                    idempotency_key=request.idempotency_key,
                    client_message={
                        "text": request.user_message,
                        "sanitized": sanitized_prompt,
                        "injection_findings": injection_findings,
                    },
                    input_sha256=input_sha256,
                    status=AiTurnStatus.QUEUED,
                    runtime_kind=request.runtime_kind,
                    provider=request.provider,
                    model=request.model,
                    capability=request.capability,
                    workflow_run_id=f"local-{uuid4()}",
                    attempt_count=0,
                    created_at=now,
                    updated_at=now,
                )
                self._turns[turn.id] = turn
                self._turn_requests[turn.id] = request
                self._session_turns.setdefault(request.session_id, []).append(turn.id)
                self._idempotency_turns[idem_key] = turn.id
                self._turn_tool_calls[turn.id] = []
                self._turn_artifacts[turn.id] = []
                self._turn_pending_approvals[turn.id] = None

        if cached_turn_id is not None:
            return self._build_result(cached_turn_id, workspace_id=request.workspace_id)

        # Commit turn_queued BEFORE executing any step so turn is durably visible.
        self.event_store.append_event(
            request.session_id,
            workspace_id=request.workspace_id,
            turn_id=turn.id,
            event_type=AiEventType.TURN_QUEUED,
            payload={
                "turn_number": turn.turn_number,
                "idempotency_key": request.idempotency_key,
                "input_sha256": input_sha256,
                "injection_findings": injection_findings,
            },
            source=AiEventSource.API,
        )

        self.context_manager.append_message(
            session_id=request.session_id,
            workspace_id=request.workspace_id,
            turn_id=turn.id,
            role=AiMessageRole.USER,
            content={"text": request.user_message},
            visibility=AiVisibility.USER,
        )

        return self._execute_turn(turn.id, request=request, resume_from_checkpoint=None)

    def _execute_turn(
        self,
        turn_id: UUID,
        *,
        request: StartTurnRequest,
        resume_from_checkpoint: CheckpointState | None,
    ) -> TurnExecutionResult:
        started_monotonic = time.monotonic()
        now = datetime.now(UTC)
        tenant_id = request.tenant_id or request.workspace_id

        with self._lock:
            current_turn = self._turns[turn_id]
            updated_turn = current_turn.model_copy(
                update={
                    "status": AiTurnStatus.RUNNING,
                    "attempt_count": current_turn.attempt_count + 1,
                    "started_at": current_turn.started_at or now,
                    "last_heartbeat_at": now,
                    "updated_at": now,
                }
            )
            self._turns[turn_id] = updated_turn
            self._turn_pending_approvals[turn_id] = None

        self.event_store.append_event(
            request.session_id,
            workspace_id=request.workspace_id,
            turn_id=turn_id,
            event_type=AiEventType.TURN_STARTED,
            payload={
                "attempt_count": updated_turn.attempt_count,
                "resumed": resume_from_checkpoint is not None,
            },
            source=AiEventSource.WORKFLOW,
        )

        completed_keys: list[str] = (
            list(resume_from_checkpoint.completed_tool_idempotency_keys)
            if resume_from_checkpoint is not None
            else []
        )
        recorded_artifacts: list[UUID] = (
            list(resume_from_checkpoint.artifact_refs) if resume_from_checkpoint is not None else []
        )
        plan_steps = [f"tool:{tr.tool_name}" for tr in request.tool_requests] + ["synthesize"]

        seq = self.event_store.get_last_sequence(
            request.session_id, workspace_id=request.workspace_id
        )
        start_cp = self.checkpoint_manager.create_checkpoint(
            session_id=request.session_id,
            workspace_id=request.workspace_id,
            turn_id=turn_id,
            sequence=seq,
            checkpoint_type=AiCheckpointType.TURN_START,
            state=CheckpointState(
                current_plan=plan_steps,
                completed_tool_idempotency_keys=completed_keys,
                artifact_refs=recorded_artifacts,
                policy_snapshot=request.memory_policy.model_dump(mode="json"),
                metadata=dict(request.metadata),
            ),
        )
        self.event_store.append_event(
            request.session_id,
            workspace_id=request.workspace_id,
            turn_id=turn_id,
            event_type=AiEventType.CHECKPOINT_CREATED,
            payload={
                "checkpoint_id": str(start_cp.id),
                "checkpoint_type": AiCheckpointType.TURN_START.value,
                "state_sha256": start_cp.state_sha256,
            },
            source=AiEventSource.WORKFLOW,
        )

        self.event_store.append_event(
            request.session_id,
            workspace_id=request.workspace_id,
            turn_id=turn_id,
            event_type=AiEventType.STATUS_UPDATE,
            payload={"phase": "executing_tools", "tool_count": len(request.tool_requests)},
            source=AiEventSource.WORKFLOW,
        )

        executed_tool_calls: list[AiToolCallRecord] = []
        for idx, tool_req in enumerate(request.tool_requests):
            # Skip re-executing tools already completed (checkpoint or idempotency cache)
            cached_call = self.tool_registry.get_cached_call(
                request.workspace_id, tool_req.idempotency_key
            )
            if tool_req.idempotency_key in completed_keys and cached_call is not None:
                executed_tool_calls.append(cached_call)
                continue

            invocation = ToolInvocation(
                tool_name=tool_req.tool_name,
                arguments=tool_req.arguments,
                idempotency_key=tool_req.idempotency_key,
                workspace_id=request.workspace_id,
                client_id=request.client_id,
                session_id=request.session_id,
                turn_id=turn_id,
                actor_user_id=request.actor_user_id,
                granted_scopes=tool_req.granted_scopes,
            )

            decision = self.tool_registry.evaluate_policy(invocation)
            if not decision.allowed:
                fail_now = datetime.now(UTC)
                failed_turn = self._turns[turn_id].model_copy(
                    update={
                        "status": AiTurnStatus.FAILED,
                        "completed_at": fail_now,
                        "error_code": ErrorCode.AI_TOOL_NOT_ALLOWED.value,
                        "error_summary": decision.reason,
                        "updated_at": fail_now,
                    }
                )
                self._save_turn(failed_turn)
                self.event_store.append_event(
                    request.session_id,
                    workspace_id=request.workspace_id,
                    turn_id=turn_id,
                    event_type=AiEventType.TURN_FAILED,
                    payload={
                        "error_code": ErrorCode.AI_TOOL_NOT_ALLOWED.value,
                        "reason": decision.reason,
                    },
                    source=AiEventSource.TOOL,
                )
                self._record_span(
                    name="ai_runtime.turn",
                    tenant_id=tenant_id,
                    request=request,
                    turn_id=turn_id,
                    status="error",
                    started_monotonic=started_monotonic,
                    error_message=decision.reason,
                )
                if "schema" in decision.reason.lower():
                    raise SchemaInvalidRuntimeError(
                        decision.reason, code=ErrorCode.SCHEMA_VALIDATION_FAILED
                    )
                if "scope" in decision.reason.lower():
                    raise PermissionDeniedError(
                        decision.reason, code=ErrorCode.AI_TOOL_SCOPE_DENIED
                    )
                raise PermissionDeniedError(decision.reason, code=ErrorCode.AI_TOOL_NOT_ALLOWED)

            self.event_store.append_event(
                request.session_id,
                workspace_id=request.workspace_id,
                turn_id=turn_id,
                event_type=AiEventType.TOOL_REQUESTED,
                payload={
                    "tool_name": tool_req.tool_name,
                    "idempotency_key": tool_req.idempotency_key,
                    "subject_sha256": decision.subject_sha256,
                    "requires_approval": decision.requires_approval,
                },
                source=AiEventSource.TOOL,
            )

            verified_approval: AiApprovalRecord | None = None
            if decision.requires_approval:
                with self._lock:
                    approved_record = self._turn_approved_by_key.get(
                        (turn_id, tool_req.idempotency_key)
                    )

                subject_hash = decision.subject_sha256 or compute_sha256(tool_req.arguments)
                if approved_record is None:
                    req_spec = decision.approval_requirement
                    approval_type = (
                        req_spec.approval_type
                        if req_spec is not None and req_spec.approval_type is not None
                        else AiApprovalType.EXTERNAL_WRITE
                    )
                    required_perm = (
                        req_spec.required_permission if req_spec is not None else "ai:approve"
                    )
                    ttl_seconds = req_spec.ttl_seconds if req_spec is not None else 3600
                    pending_tool_call_id = uuid4()

                    approval = self.approval_service.request_approval(
                        workspace_id=request.workspace_id,
                        session_id=request.session_id,
                        turn_id=turn_id,
                        tool_call_id=pending_tool_call_id,
                        approval_type=approval_type,
                        subject_sha256=subject_hash,
                        requested_by_user_id=request.actor_user_id,
                        required_permission=required_perm,
                        scope={
                            "tool_name": tool_req.tool_name,
                            "idempotency_key": tool_req.idempotency_key,
                            "target": tool_req.target,
                        },
                        ttl_seconds=ttl_seconds,
                    )

                    wait_seq = self.event_store.get_last_sequence(
                        request.session_id, workspace_id=request.workspace_id
                    )
                    wait_cp = self.checkpoint_manager.create_checkpoint(
                        session_id=request.session_id,
                        workspace_id=request.workspace_id,
                        turn_id=turn_id,
                        sequence=wait_seq,
                        checkpoint_type=AiCheckpointType.APPROVAL_WAIT,
                        state=CheckpointState(
                            current_plan=plan_steps,
                            completed_steps=[f"tool:{c.tool_name}" for c in executed_tool_calls],
                            pending_tool_call_ids=[pending_tool_call_id],
                            completed_tool_idempotency_keys=list(completed_keys),
                            pending_approval_ids=[approval.id],
                            artifact_refs=list(recorded_artifacts),
                            policy_snapshot=request.memory_policy.model_dump(mode="json"),
                            metadata={
                                "paused_tool_name": tool_req.tool_name,
                                "paused_tool_idempotency_key": tool_req.idempotency_key,
                            },
                        ),
                    )
                    self.event_store.append_event(
                        request.session_id,
                        workspace_id=request.workspace_id,
                        turn_id=turn_id,
                        event_type=AiEventType.CHECKPOINT_CREATED,
                        payload={
                            "checkpoint_id": str(wait_cp.id),
                            "checkpoint_type": AiCheckpointType.APPROVAL_WAIT.value,
                            "state_sha256": wait_cp.state_sha256,
                        },
                        source=AiEventSource.WORKFLOW,
                    )
                    self.event_store.append_event(
                        request.session_id,
                        workspace_id=request.workspace_id,
                        turn_id=turn_id,
                        event_type=AiEventType.APPROVAL_REQUESTED,
                        payload={
                            "approval_id": str(approval.id),
                            "tool_call_id": str(pending_tool_call_id),
                            "tool_name": tool_req.tool_name,
                            "approval_type": approval.approval_type.value,
                            "subject_sha256": approval.subject_sha256,
                            "expires_at": approval.expires_at.isoformat(),
                        },
                        source=AiEventSource.APPROVAL,
                    )

                    pause_now = datetime.now(UTC)
                    with self._lock:
                        self._turns[turn_id] = self._turns[turn_id].model_copy(
                            update={
                                "status": AiTurnStatus.WAITING_APPROVAL,
                                "last_heartbeat_at": pause_now,
                                "updated_at": pause_now,
                            }
                        )
                        self._turn_tool_calls[turn_id] = list(executed_tool_calls)
                        self._turn_pending_approvals[turn_id] = approval
                        self._approval_to_tool_key[approval.id] = tool_req.idempotency_key

                    self._record_span(
                        name="ai_runtime.turn.paused_approval",
                        tenant_id=tenant_id,
                        request=request,
                        turn_id=turn_id,
                        status="ok",
                        started_monotonic=started_monotonic,
                        attributes={"approval_id": str(approval.id), "tool": tool_req.tool_name},
                    )
                    return self._build_result(turn_id, workspace_id=request.workspace_id)

                req_spec = decision.approval_requirement
                requires_remote = bool(
                    req_spec is not None and req_spec.requires_remote_verification
                )
                if requires_remote and self.remote_verifier is None:
                    raise ServiceUnavailableError(
                        "Remote state verifier is required "
                        f"before executing '{tool_req.tool_name}'",
                        code=ErrorCode.SERVICE_UNAVAILABLE,
                        details={"tool_name": tool_req.tool_name},
                    )
                use_verifier = self.remote_verifier if requires_remote else None
                target_label = tool_req.target or tool_req.tool_name
                verified_approval = self.approval_service.verify_approval_for_execution(
                    approved_record.id,
                    workspace_id=request.workspace_id,
                    current_subject_sha256=subject_hash,
                    remote_verifier=use_verifier,
                    idempotency_key=tool_req.idempotency_key,
                    target=target_label,
                )

            self.event_store.append_event(
                request.session_id,
                workspace_id=request.workspace_id,
                turn_id=turn_id,
                event_type=AiEventType.TOOL_STARTED,
                payload={
                    "tool_name": tool_req.tool_name,
                    "idempotency_key": tool_req.idempotency_key,
                },
                source=AiEventSource.TOOL,
            )

            try:
                tool_record = self.tool_registry.execute(invocation, approval=verified_approval)
            except Exception as exc:
                fail_now = datetime.now(UTC)
                self._save_turn(
                    self._turns[turn_id].model_copy(
                        update={
                            "status": AiTurnStatus.FAILED,
                            "completed_at": fail_now,
                            "error_code": getattr(exc, "code", ErrorCode.INTERNAL_ERROR).value
                            if hasattr(getattr(exc, "code", None), "value")
                            else ErrorCode.INTERNAL_ERROR.value,
                            "error_summary": str(exc)[:300],
                            "updated_at": fail_now,
                        }
                    )
                )
                self.event_store.append_event(
                    request.session_id,
                    workspace_id=request.workspace_id,
                    turn_id=turn_id,
                    event_type=AiEventType.TURN_FAILED,
                    payload={"tool_name": tool_req.tool_name, "reason": str(exc)[:300]},
                    source=AiEventSource.TOOL,
                )
                self._record_span(
                    name="ai_runtime.turn.tool_error",
                    tenant_id=tenant_id,
                    request=request,
                    turn_id=turn_id,
                    status="error",
                    started_monotonic=started_monotonic,
                    error_message=str(exc),
                )
                raise

            if (
                verified_approval is not None
                and decision.approval_requirement is not None
                and decision.approval_requirement.requires_remote_verification
                and isinstance(self.remote_verifier, InMemoryRemoteStateVerifier)
            ):
                self.remote_verifier.mark_confirmed(
                    request.workspace_id,
                    tool_req.idempotency_key,
                    tool_req.target or tool_req.tool_name,
                )
            executed_tool_calls.append(tool_record)
            if tool_req.idempotency_key not in completed_keys:
                completed_keys.append(tool_req.idempotency_key)

            self.context_manager.append_message(
                session_id=request.session_id,
                workspace_id=request.workspace_id,
                turn_id=turn_id,
                role=AiMessageRole.TOOL,
                content={
                    "tool_name": tool_record.tool_name,
                    "result": tool_record.result_preview or {},
                },
                visibility=AiVisibility.USER,
            )

            self.event_store.append_event(
                request.session_id,
                workspace_id=request.workspace_id,
                turn_id=turn_id,
                event_type=AiEventType.TOOL_COMPLETED,
                payload={
                    "tool_call_id": str(tool_record.id),
                    "tool_name": tool_record.tool_name,
                    "idempotency_key": tool_record.idempotency_key,
                    "result_sha256": tool_record.result_sha256,
                    "status": tool_record.status.value,
                },
                source=AiEventSource.TOOL,
            )

            tb_seq = self.event_store.get_last_sequence(
                request.session_id, workspace_id=request.workspace_id
            )
            tb_cp = self.checkpoint_manager.create_checkpoint(
                session_id=request.session_id,
                workspace_id=request.workspace_id,
                turn_id=turn_id,
                sequence=tb_seq,
                checkpoint_type=AiCheckpointType.TOOL_BOUNDARY,
                state=CheckpointState(
                    current_plan=plan_steps,
                    completed_steps=[f"tool:{c.tool_name}" for c in executed_tool_calls],
                    completed_tool_idempotency_keys=list(completed_keys),
                    artifact_refs=list(recorded_artifacts),
                    policy_snapshot=request.memory_policy.model_dump(mode="json"),
                ),
            )
            self.event_store.append_event(
                request.session_id,
                workspace_id=request.workspace_id,
                turn_id=turn_id,
                event_type=AiEventType.CHECKPOINT_CREATED,
                payload={
                    "checkpoint_id": str(tb_cp.id),
                    "checkpoint_type": AiCheckpointType.TOOL_BOUNDARY.value,
                    "state_sha256": tb_cp.state_sha256,
                },
                source=AiEventSource.WORKFLOW,
            )

            beat_now = datetime.now(UTC)
            with self._lock:
                self._turns[turn_id] = self._turns[turn_id].model_copy(
                    update={"last_heartbeat_at": beat_now, "updated_at": beat_now}
                )
                self._turn_tool_calls[turn_id] = list(executed_tool_calls)

            if self._post_tool_hook is not None:
                self._post_tool_hook(idx, tool_record)

        # Synthesize final output, artifact, and usage
        if self._response_generator is not None:
            try:
                response_text, artifact_data, usage_dict = self._response_generator(
                    request, executed_tool_calls
                )
            except Exception as exc:
                fail_now = datetime.now(UTC)
                self._save_turn(
                    self._turns[turn_id].model_copy(
                        update={
                            "status": AiTurnStatus.FAILED,
                            "completed_at": fail_now,
                            "error_code": getattr(
                                exc, "code", ErrorCode.EXTERNAL_SERVICE_ERROR
                            ).value
                            if hasattr(getattr(exc, "code", None), "value")
                            else ErrorCode.EXTERNAL_SERVICE_ERROR.value,
                            "error_summary": str(exc)[:300],
                            "updated_at": fail_now,
                        }
                    )
                )
                self.event_store.append_event(
                    request.session_id,
                    workspace_id=request.workspace_id,
                    turn_id=turn_id,
                    event_type=AiEventType.TURN_FAILED,
                    payload={"reason": str(exc)[:300]},
                    source=AiEventSource.PROVIDER,
                )
                self._record_span(
                    name="ai_runtime.turn.provider_error",
                    tenant_id=tenant_id,
                    request=request,
                    turn_id=turn_id,
                    status="error",
                    started_monotonic=started_monotonic,
                    error_message=str(exc),
                )
                raise
        else:
            tool_summary = ", ".join(tc.tool_name for tc in executed_tool_calls) or "none"
            response_text = (
                f"Completed durable turn for '{request.user_message[:80]}' (tools: {tool_summary})."
            )
            artifact_data = {
                "summary": response_text,
                "tools_executed": [tc.tool_name for tc in executed_tool_calls],
                "tool_result_hashes": [tc.result_sha256 for tc in executed_tool_calls],
            }
            usage_dict = {
                "provider": request.provider,
                "model": request.model,
                "input_units": max(64, len(request.user_message) // 4),
                "output_units": max(64, len(response_text) // 4),
                "estimated_cost_usd": "0.0005",
            }

        self.event_store.append_event(
            request.session_id,
            workspace_id=request.workspace_id,
            turn_id=turn_id,
            event_type=AiEventType.TEXT_DELTA,
            payload={"delta": response_text, "is_final": True},
            source=AiEventSource.PROVIDER,
        )

        self.context_manager.append_message(
            session_id=request.session_id,
            workspace_id=request.workspace_id,
            turn_id=turn_id,
            role=AiMessageRole.ASSISTANT,
            content={"text": response_text},
            visibility=AiVisibility.USER,
        )

        scrubbed_art = scrub_secrets(artifact_data)
        safe_art_data: dict[str, Any] = scrubbed_art if isinstance(scrubbed_art, dict) else {}
        artifact = AiArtifactRecord(
            workspace_id=request.workspace_id,
            session_id=request.session_id,
            turn_id=turn_id,
            artifact_type="turn_response",
            schema_id="metuse.turn_response.v1",
            schema_version="v1",
            data=safe_art_data,
            content_sha256=compute_sha256(safe_art_data),
            status=AiArtifactStatus.VALIDATED,
        )
        recorded_artifacts.append(artifact.id)
        self.event_store.append_event(
            request.session_id,
            workspace_id=request.workspace_id,
            turn_id=turn_id,
            event_type=AiEventType.ARTIFACT_EMITTED,
            payload={
                "artifact_id": str(artifact.id),
                "artifact_type": artifact.artifact_type,
                "schema_id": artifact.schema_id,
                "content_sha256": artifact.content_sha256,
            },
            source=AiEventSource.WORKFLOW,
        )

        self.event_store.append_event(
            request.session_id,
            workspace_id=request.workspace_id,
            turn_id=turn_id,
            event_type=AiEventType.USAGE_RECORDED,
            payload={
                "provider": str(usage_dict.get("provider", request.provider)),
                "model": str(usage_dict.get("model", request.model)),
                "input_units": int(usage_dict.get("input_units", 0)),
                "output_units": int(usage_dict.get("output_units", 0)),
                "estimated_cost_usd": str(usage_dict.get("estimated_cost_usd", Decimal("0"))),
            },
            source=AiEventSource.PROVIDER,
        )

        reading = self.context_manager.get_context_reading(
            request.session_id,
            workspace_id=request.workspace_id,
            policy=request.memory_policy,
        )
        if reading.compaction_recommended:
            comp_seq = self.event_store.get_last_sequence(
                request.session_id, workspace_id=request.workspace_id
            )
            comp_cp, _summary = self.context_manager.compact_session(
                request.session_id,
                workspace_id=request.workspace_id,
                policy=request.memory_policy,
                checkpoint_manager=self.checkpoint_manager,
                sequence=comp_seq,
                turn_id=turn_id,
                artifact_refs=recorded_artifacts,
            )
            self.event_store.append_event(
                request.session_id,
                workspace_id=request.workspace_id,
                turn_id=turn_id,
                event_type=AiEventType.CONTEXT_COMPACTED,
                payload={"checkpoint_id": str(comp_cp.id)},
                source=AiEventSource.WORKFLOW,
            )

        done_seq = self.event_store.get_last_sequence(
            request.session_id, workspace_id=request.workspace_id
        )
        done_cp = self.checkpoint_manager.create_checkpoint(
            session_id=request.session_id,
            workspace_id=request.workspace_id,
            turn_id=turn_id,
            sequence=done_seq,
            checkpoint_type=AiCheckpointType.TURN_COMPLETE,
            state=CheckpointState(
                current_plan=plan_steps,
                completed_steps=plan_steps,
                completed_tool_idempotency_keys=list(completed_keys),
                artifact_refs=list(recorded_artifacts),
                policy_snapshot=request.memory_policy.model_dump(mode="json"),
            ),
        )
        self.event_store.append_event(
            request.session_id,
            workspace_id=request.workspace_id,
            turn_id=turn_id,
            event_type=AiEventType.CHECKPOINT_CREATED,
            payload={
                "checkpoint_id": str(done_cp.id),
                "checkpoint_type": AiCheckpointType.TURN_COMPLETE.value,
                "state_sha256": done_cp.state_sha256,
            },
            source=AiEventSource.WORKFLOW,
        )

        done_now = datetime.now(UTC)
        with self._lock:
            self._turns[turn_id] = self._turns[turn_id].model_copy(
                update={
                    "status": AiTurnStatus.SUCCEEDED,
                    "completed_at": done_now,
                    "last_heartbeat_at": done_now,
                    "usage": usage_dict,
                    "updated_at": done_now,
                }
            )
            self._turn_tool_calls[turn_id] = list(executed_tool_calls)
            self._turn_artifacts[turn_id] = [artifact]
            self._turn_pending_approvals[turn_id] = None

        self.event_store.append_event(
            request.session_id,
            workspace_id=request.workspace_id,
            turn_id=turn_id,
            event_type=AiEventType.TURN_COMPLETED,
            payload={
                "turn_id": str(turn_id),
                "artifact_ids": [str(artifact.id)],
                "status": AiTurnStatus.SUCCEEDED.value,
            },
            source=AiEventSource.WORKFLOW,
        )

        self._record_span(
            name="ai_runtime.turn.completed",
            tenant_id=tenant_id,
            request=request,
            turn_id=turn_id,
            status="ok",
            started_monotonic=started_monotonic,
            attributes={"tools_executed": len(executed_tool_calls)},
        )
        return self._build_result(turn_id, workspace_id=request.workspace_id)

    def _record_span(
        self,
        *,
        name: str,
        tenant_id: UUID,
        request: StartTurnRequest,
        turn_id: UUID,
        status: Literal["ok", "error"],
        started_monotonic: float,
        attributes: dict[str, Any] | None = None,
        error_message: str | None = None,
    ) -> None:
        latency_ms = max(0, int((time.monotonic() - started_monotonic) * 1000))
        turn = self._turns.get(turn_id)
        span = TraceSpan(
            name=name,
            tenant_id=tenant_id,
            workspace_id=request.workspace_id,
            session_id=request.session_id,
            turn_id=turn_id,
            run_id=turn.workflow_run_id if turn is not None else None,
            provider=request.provider,
            model=request.model,
            status=status,
            ended_at=datetime.now(UTC),
            latency_ms=latency_ms,
            attributes=attributes or {},
            error_message=error_message,
        )
        self.observability_sink.record_span(span)

    def resolve_approval_and_resume(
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
    ) -> TurnExecutionResult:
        """Resolve a pending approval and immediately resume or fail the paused turn."""
        resolved = self.approval_service.resolve_approval(
            approval_id,
            workspace_id=workspace_id,
            reviewer_user_id=reviewer_user_id,
            reviewer_role=reviewer_role,
            decision=decision,
            review_notes=review_notes,
            expected_subject_sha256=expected_subject_sha256,
            now=now,
        )
        self.event_store.append_event(
            resolved.session_id,
            workspace_id=workspace_id,
            turn_id=resolved.turn_id,
            event_type=AiEventType.APPROVAL_RESOLVED,
            payload={
                "approval_id": str(resolved.id),
                "decision": decision,
                "status": resolved.status.value,
                "reviewer_user_id": str(reviewer_user_id),
                "subject_sha256": resolved.subject_sha256,
            },
            source=AiEventSource.APPROVAL,
        )

        turn = self._get_turn_scoped(resolved.turn_id, workspace_id=workspace_id)
        if decision == "rejected":
            rej_now = now or datetime.now(UTC)
            failed_turn = turn.model_copy(
                update={
                    "status": AiTurnStatus.FAILED,
                    "completed_at": rej_now,
                    "error_code": ErrorCode.AI_APPROVAL_REQUIRED.value,
                    "error_summary": resolved.review_notes or "Approval rejected by reviewer",
                    "updated_at": rej_now,
                }
            )
            self._save_turn(failed_turn)
            with self._lock:
                self._turn_pending_approvals[turn.id] = None
            self.event_store.append_event(
                resolved.session_id,
                workspace_id=workspace_id,
                turn_id=resolved.turn_id,
                event_type=AiEventType.TURN_FAILED,
                payload={
                    "error_code": ErrorCode.AI_APPROVAL_REQUIRED.value,
                    "reason": "approval_rejected",
                    "approval_id": str(resolved.id),
                },
                source=AiEventSource.APPROVAL,
            )
            return self._build_result(turn.id, workspace_id=workspace_id)

        with self._lock:
            tool_key = self._approval_to_tool_key.get(resolved.id)
            if tool_key is not None:
                self._turn_approved_by_key[(resolved.turn_id, tool_key)] = resolved
            request = self._turn_requests[resolved.turn_id]

        latest_cp = self.checkpoint_manager.get_latest_checkpoint(
            resolved.session_id, workspace_id=workspace_id
        )
        cp_state = (
            self.checkpoint_manager.restore_state(latest_cp) if latest_cp is not None else None
        )
        return self._execute_turn(
            resolved.turn_id, request=request, resume_from_checkpoint=cp_state
        )

    def resume_session(
        self,
        session_id: UUID,
        *,
        workspace_id: UUID,
        actor_user_id: UUID | None = None,
    ) -> TurnExecutionResult:
        """Resume the latest resumable turn in a session from its latest verified checkpoint."""
        _ = actor_user_id
        with self._lock:
            turn_ids = list(self._session_turns.get(session_id, []))
        if not turn_ids:
            raise NotFoundError(f"No turns found for session '{session_id}'")

        latest_turn_id = turn_ids[-1]
        turn = self._get_turn_scoped(latest_turn_id, workspace_id=workspace_id)
        latest_cp = self.checkpoint_manager.get_latest_checkpoint(
            session_id, workspace_id=workspace_id
        )
        cp_state = (
            self.checkpoint_manager.restore_state(latest_cp) if latest_cp is not None else None
        )

        if turn.status == AiTurnStatus.SUCCEEDED:
            return self._build_result(turn.id, workspace_id=workspace_id)

        if turn.status == AiTurnStatus.WAITING_APPROVAL:
            with self._lock:
                pending = self._turn_pending_approvals.get(turn.id)
            if pending is not None:
                refreshed = self.approval_service.get_approval(
                    pending.id, workspace_id=workspace_id
                )
                if refreshed.status == AiApprovalStatus.PENDING:
                    return self._build_result(turn.id, workspace_id=workspace_id)
                if refreshed.status == AiApprovalStatus.APPROVED:
                    with self._lock:
                        tool_key = self._approval_to_tool_key.get(refreshed.id)
                        if tool_key is not None:
                            self._turn_approved_by_key[(turn.id, tool_key)] = refreshed

        if turn.status == AiTurnStatus.RUNNING:
            raise ConflictError(
                f"Turn '{turn.id}' is currently running and cannot be resumed concurrently",
                code=ErrorCode.INVALID_STATE_TRANSITION,
            )

        if turn.status == AiTurnStatus.CANCELLED:
            raise ConflictError(
                f"Turn '{turn.id}' is cancelled and cannot be resumed",
                code=ErrorCode.AI_TURN_CANCELLED,
            )

        with self._lock:
            request = self._turn_requests[turn.id]
        return self._execute_turn(turn.id, request=request, resume_from_checkpoint=cp_state)

    def interrupt_turn(
        self,
        session_id: UUID,
        turn_id: UUID,
        *,
        workspace_id: UUID,
        reason: str = "interrupted",
    ) -> AiTurnRecord:
        """Mark a running or queued turn as interrupted (recoverable via resume_session)."""
        turn = self._get_turn_scoped(turn_id, workspace_id=workspace_id)
        if turn.session_id != session_id:
            raise NotFoundError(f"Turn '{turn_id}' does not belong to session '{session_id}'")
        now = datetime.now(UTC)
        updated = turn.model_copy(
            update={
                "status": AiTurnStatus.INTERRUPTED,
                "error_summary": reason,
                "updated_at": now,
            }
        )
        self._save_turn(updated)
        self.event_store.append_event(
            session_id,
            workspace_id=workspace_id,
            turn_id=turn_id,
            event_type=AiEventType.TURN_INTERRUPTED,
            payload={"reason": reason, "recoverable": True},
            source=AiEventSource.WORKFLOW,
        )
        return updated

    def cancel_turn(
        self,
        session_id: UUID,
        turn_id: UUID,
        *,
        workspace_id: UUID,
        reason: str = "cancelled_by_user",
    ) -> AiTurnRecord:
        """Explicitly cancel a non-terminal turn and emit a cancellation event."""
        turn = self._get_turn_scoped(turn_id, workspace_id=workspace_id)
        if turn.session_id != session_id:
            raise NotFoundError(f"Turn '{turn_id}' does not belong to session '{session_id}'")
        if turn.status == AiTurnStatus.SUCCEEDED:
            raise ConflictError(
                f"Turn '{turn_id}' already succeeded and cannot be cancelled",
                code=ErrorCode.INVALID_STATE_TRANSITION,
            )
        now = datetime.now(UTC)
        updated = turn.model_copy(
            update={
                "status": AiTurnStatus.CANCELLED,
                "stop_requested_at": now,
                "completed_at": now,
                "error_code": ErrorCode.AI_TURN_CANCELLED.value,
                "error_summary": reason,
                "updated_at": now,
            }
        )
        self._save_turn(updated)
        self.event_store.append_event(
            session_id,
            workspace_id=workspace_id,
            turn_id=turn_id,
            event_type=AiEventType.TURN_FAILED,
            payload={
                "cancelled": True,
                "error_code": ErrorCode.AI_TURN_CANCELLED.value,
                "reason": reason,
            },
            source=AiEventSource.API,
        )
        return updated

    def retry_turn(
        self,
        session_id: UUID,
        turn_id: UUID,
        *,
        workspace_id: UUID,
    ) -> TurnExecutionResult:
        """Retry a failed or interrupted turn within max_attempts without duplicating tools."""
        turn = self._get_turn_scoped(turn_id, workspace_id=workspace_id)
        if turn.session_id != session_id:
            raise NotFoundError(f"Turn '{turn_id}' does not belong to session '{session_id}'")
        if turn.status not in {AiTurnStatus.FAILED, AiTurnStatus.INTERRUPTED}:
            raise ConflictError(
                f"Turn '{turn_id}' cannot be retried from status '{turn.status.value}'",
                code=ErrorCode.INVALID_STATE_TRANSITION,
            )
        if turn.attempt_count >= turn.max_attempts:
            raise ConflictError(
                f"Turn '{turn_id}' exhausted max_attempts ({turn.max_attempts})",
                code=ErrorCode.CONFLICT,
            )
        with self._lock:
            request = self._turn_requests[turn.id]
        latest_cp = self.checkpoint_manager.get_latest_checkpoint(
            session_id, workspace_id=workspace_id
        )
        cp_state = (
            self.checkpoint_manager.restore_state(latest_cp) if latest_cp is not None else None
        )
        return self._execute_turn(turn.id, request=request, resume_from_checkpoint=cp_state)

    def replay_events(
        self,
        session_id: UUID,
        *,
        workspace_id: UUID,
        after_sequence: int = 0,
        visibility: AiVisibility | None = None,
        limit: int = 500,
    ) -> list[AiEventRecord]:
        """Replay strictly sequence-ordered events after a sequence watermark."""
        return self.event_store.list_events(
            session_id,
            workspace_id=workspace_id,
            after_sequence=after_sequence,
            visibility=visibility,
            limit=limit,
        )

    def scan_stale_turns(
        self,
        *,
        now: datetime | None = None,
        heartbeat_timeout_seconds: int = 120,
        workspace_id: UUID | None = None,
    ) -> list[AiTurnRecord]:
        """Watchdog marking stale RUNNING turns as INTERRUPTED without duplicating execution."""
        current_time = now or datetime.now(UTC)
        cutoff = current_time - timedelta(seconds=heartbeat_timeout_seconds)
        stale_candidates: list[AiTurnRecord] = []

        with self._lock:
            for turn in self._turns.values():
                if turn.status != AiTurnStatus.RUNNING:
                    continue
                if workspace_id is not None and turn.workspace_id != workspace_id:
                    continue
                heartbeat = turn.last_heartbeat_at or turn.started_at or turn.created_at
                if heartbeat <= cutoff:
                    stale_candidates.append(turn)

        interrupted: list[AiTurnRecord] = []
        for candidate in stale_candidates:
            updated = candidate.model_copy(
                update={
                    "status": AiTurnStatus.INTERRUPTED,
                    "error_summary": "heartbeat_timeout",
                    "updated_at": current_time,
                }
            )
            self._save_turn(updated)
            self.event_store.append_event(
                candidate.session_id,
                workspace_id=candidate.workspace_id,
                turn_id=candidate.id,
                event_type=AiEventType.TURN_INTERRUPTED,
                payload={
                    "reason": "heartbeat_timeout",
                    "heartbeat_timeout_seconds": heartbeat_timeout_seconds,
                    "recoverable": True,
                },
                source=AiEventSource.WORKFLOW,
            )
            interrupted.append(updated)
        return interrupted


class VercelWorkflowExecutor:
    """HTTP bridge dispatching durable turns to VERCEL_WORKFLOW_BASE_URL with local fallback."""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        api_token: str | None = None,
        fallback_executor: LocalDurableExecutor | None = None,
        http_client: httpx.Client | None = None,
        timeout_seconds: float = 15.0,
    ) -> None:
        resolved_url = (
            base_url if base_url is not None else os.getenv("VERCEL_WORKFLOW_BASE_URL", "")
        )
        self._base_url = resolved_url.strip().rstrip("/")
        self._api_token = (api_token or "").strip()
        self._fallback = fallback_executor or LocalDurableExecutor()
        self._http_client = http_client
        self._timeout = max(1.0, float(timeout_seconds))

    @property
    def is_remote_enabled(self) -> bool:
        return bool(self._base_url)

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self._api_token:
            headers["Authorization"] = f"Bearer {self._api_token}"
        return headers

    def _post_json(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        client = self._http_client or httpx.Client(timeout=self._timeout)
        should_close = self._http_client is None
        try:
            resp = client.post(
                f"{self._base_url}{path}",
                headers=self._headers(),
                json=body,
            )
            if resp.status_code >= 400:
                raise ExternalServiceError(
                    f"Vercel workflow bridge rejected {path} (HTTP {resp.status_code})"
                )
            data = resp.json()
            if not isinstance(data, dict):
                raise ExternalServiceError("Vercel workflow bridge returned non-object response")
            return data
        except httpx.HTTPError as exc:
            raise ExternalServiceError(
                f"Vercel workflow bridge transport failure: {type(exc).__name__}"
            ) from exc
        finally:
            if should_close:
                client.close()

    def start_turn(self, request: StartTurnRequest) -> TurnExecutionResult:
        if not self.is_remote_enabled:
            return self._fallback.start_turn(request)
        payload = self._post_json("/v1/turns", request.model_dump(mode="json"))
        return TurnExecutionResult.model_validate(payload)

    def resume_session(
        self,
        session_id: UUID,
        *,
        workspace_id: UUID,
        actor_user_id: UUID | None = None,
    ) -> TurnExecutionResult:
        if not self.is_remote_enabled:
            return self._fallback.resume_session(
                session_id, workspace_id=workspace_id, actor_user_id=actor_user_id
            )
        payload = self._post_json(
            f"/v1/sessions/{session_id}/resume",
            {
                "workspace_id": str(workspace_id),
                "actor_user_id": str(actor_user_id) if actor_user_id else None,
            },
        )
        return TurnExecutionResult.model_validate(payload)

    def interrupt_turn(
        self,
        session_id: UUID,
        turn_id: UUID,
        *,
        workspace_id: UUID,
        reason: str = "interrupted",
    ) -> AiTurnRecord:
        if not self.is_remote_enabled:
            return self._fallback.interrupt_turn(
                session_id, turn_id, workspace_id=workspace_id, reason=reason
            )
        payload = self._post_json(
            f"/v1/sessions/{session_id}/turns/{turn_id}/interrupt",
            {"workspace_id": str(workspace_id), "reason": reason},
        )
        return AiTurnRecord.model_validate(payload)

    def cancel_turn(
        self,
        session_id: UUID,
        turn_id: UUID,
        *,
        workspace_id: UUID,
        reason: str = "cancelled_by_user",
    ) -> AiTurnRecord:
        if not self.is_remote_enabled:
            return self._fallback.cancel_turn(
                session_id, turn_id, workspace_id=workspace_id, reason=reason
            )
        payload = self._post_json(
            f"/v1/sessions/{session_id}/turns/{turn_id}/cancel",
            {"workspace_id": str(workspace_id), "reason": reason},
        )
        return AiTurnRecord.model_validate(payload)

    def retry_turn(
        self,
        session_id: UUID,
        turn_id: UUID,
        *,
        workspace_id: UUID,
    ) -> TurnExecutionResult:
        if not self.is_remote_enabled:
            return self._fallback.retry_turn(session_id, turn_id, workspace_id=workspace_id)
        payload = self._post_json(
            f"/v1/sessions/{session_id}/turns/{turn_id}/retry",
            {"workspace_id": str(workspace_id)},
        )
        return TurnExecutionResult.model_validate(payload)

    def resolve_approval_and_resume(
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
    ) -> TurnExecutionResult:
        if not self.is_remote_enabled:
            return self._fallback.resolve_approval_and_resume(
                approval_id,
                workspace_id=workspace_id,
                reviewer_user_id=reviewer_user_id,
                reviewer_role=reviewer_role,
                decision=decision,
                review_notes=review_notes,
                expected_subject_sha256=expected_subject_sha256,
                now=now,
            )
        role_value = (
            reviewer_role.value if isinstance(reviewer_role, RoleName) else str(reviewer_role)
        )
        payload = self._post_json(
            f"/v1/approvals/{approval_id}/resolve",
            {
                "workspace_id": str(workspace_id),
                "reviewer_user_id": str(reviewer_user_id),
                "reviewer_role": role_value,
                "decision": decision,
                "review_notes": review_notes,
                "expected_subject_sha256": expected_subject_sha256,
            },
        )
        return TurnExecutionResult.model_validate(payload)

    def replay_events(
        self,
        session_id: UUID,
        *,
        workspace_id: UUID,
        after_sequence: int = 0,
        visibility: AiVisibility | None = None,
        limit: int = 500,
    ) -> list[AiEventRecord]:
        return self._fallback.replay_events(
            session_id,
            workspace_id=workspace_id,
            after_sequence=after_sequence,
            visibility=visibility,
            limit=limit,
        )

    def scan_stale_turns(
        self,
        *,
        now: datetime | None = None,
        heartbeat_timeout_seconds: int = 120,
        workspace_id: UUID | None = None,
    ) -> list[AiTurnRecord]:
        return self._fallback.scan_stale_turns(
            now=now,
            heartbeat_timeout_seconds=heartbeat_timeout_seconds,
            workspace_id=workspace_id,
        )
