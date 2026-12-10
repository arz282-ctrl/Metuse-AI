"""Tenant-scoped Durable AI Runtime service facade for storage, providers, tools, and runs."""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

from packages.ai_runtime.approvals import ApprovalService, InMemoryRemoteStateVerifier
from packages.ai_runtime.checkpoints import CheckpointManager
from packages.ai_runtime.context import ContextManager
from packages.ai_runtime.contracts import (
    AiApprovalRecord,
    AiArtifactRecord,
    AiCheckpointRecord,
    AiEventRecord,
    AiSessionRecord,
    AiToolCallRecord,
    AiTurnRecord,
    BlobRef,
    ContextReading,
    ProviderPolicy,
    ProviderRequest,
    ToolInvocation,
    TraceContext,
    compute_sha256,
)
from packages.ai_runtime.events import InMemoryEventStore, detect_gap, rebuild_session_projection
from packages.ai_runtime.executor import (
    LocalDurableExecutor,
    StartTurnRequest,
    TurnExecutionResult,
    TurnToolRequest,
    VercelWorkflowExecutor,
)
from packages.ai_runtime.observability import InMemoryObservabilitySink
from packages.ai_runtime.providers import (
    MuseProviderAdapter,
    ProviderHealthSnapshot,
    ProviderRouter,
)
from packages.ai_runtime.specialists import execute_specialist_durable
from packages.ai_runtime.storage import AiBlobStore
from packages.ai_runtime.tools import ToolRegistry, register_default_metuse_tools
from packages.auth.rbac import require_permission
from packages.muse_adapter import MuseAdapter
from packages.shared.config import BaseAppSettings
from packages.shared.context import TenantContext
from packages.shared.enums import (
    AiApprovalStatus,
    AiApprovalType,
    AiArtifactStatus,
    AiEventSource,
    AiEventType,
    AiRetentionClass,
    AiRuntimeKind,
    AiSessionStatus,
    AiToolCallStatus,
    AiToolScope,
    AiTurnStatus,
    AiVisibility,
    ErrorCode,
    MuseCapability,
    RoleName,
    WorkerTaskType,
)
from packages.shared.errors import (
    BadRequestError,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    ServiceUnavailableError,
    WorkspaceAccessDeniedError,
    WorkspaceContextRequiredError,
)
from packages.skill_runtime import SkillRegistry
from packages.storage.protocol import PresignedDownloadUrl, StorageBackend

_ROLE_DEFAULT_TOOL_SCOPES: dict[RoleName, tuple[AiToolScope, ...]] = {
    RoleName.AGENCY_OWNER: tuple(AiToolScope),
    RoleName.AGENCY_ADMIN: tuple(AiToolScope),
    RoleName.CREATOR_OWNER: tuple(AiToolScope),
    RoleName.AGENCY_MEMBER: (
        AiToolScope.WORKSPACE_READ,
        AiToolScope.BRAND_READ,
        AiToolScope.ASSET_READ,
        AiToolScope.CONTENT_WRITE,
        AiToolScope.VIDEO_GENERATE,
        AiToolScope.PUBLISH_PREPARE,
        AiToolScope.ADS_READ,
    ),
    RoleName.CLIENT_REVIEWER: (
        AiToolScope.WORKSPACE_READ,
        AiToolScope.BRAND_READ,
        AiToolScope.ASSET_READ,
    ),
    RoleName.CLIENT_VIEWER: (
        AiToolScope.WORKSPACE_READ,
        AiToolScope.BRAND_READ,
        AiToolScope.ASSET_READ,
    ),
}


class SessionDetailOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session: AiSessionRecord
    turns: list[AiTurnRecord] = Field(default_factory=list)
    approvals: list[AiApprovalRecord] = Field(default_factory=list)
    artifacts: list[AiArtifactRecord] = Field(default_factory=list)
    tool_calls: list[AiToolCallRecord] = Field(default_factory=list)
    context: ContextReading
    latest_checkpoint: AiCheckpointRecord | None = None


class TurnSubmitOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    turn: AiTurnRecord
    events: list[AiEventRecord] = Field(default_factory=list)
    session: AiSessionRecord
    pending_approval: AiApprovalRecord | None = None
    artifact: AiArtifactRecord | None = None


class ResumeSessionOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session: AiSessionRecord
    turn: AiTurnRecord | None = None
    events: list[AiEventRecord] = Field(default_factory=list)


class CompactSessionOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    checkpoint: AiCheckpointRecord
    summary: str
    context: ContextReading


class EventReplayOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    events: list[AiEventRecord] = Field(default_factory=list)
    last_sequence: int = Field(default=0, ge=0)
    has_gap: bool = False


class ApprovalResolveOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    approval: AiApprovalRecord
    resumed_session: AiSessionRecord | None = None
    events: list[AiEventRecord] = Field(default_factory=list)


class OperatorHealthOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    durable_enabled: bool
    tools_enabled: bool
    approvals_enabled: bool
    providers: list[ProviderHealthSnapshot] = Field(default_factory=list)
    active_sessions: int = Field(default=0, ge=0)
    stale_turns_recovered: int = Field(default=0, ge=0)
    recorded_spans: int = Field(default=0, ge=0)


class AiRuntimeService:
    """Application-level durable AI runtime coordinator enforcing tenancy, RBAC, and flags."""

    def __init__(
        self,
        *,
        settings: BaseAppSettings,
        storage: StorageBackend,
        muse_adapter: MuseAdapter,
        skill_registry: SkillRegistry,
    ) -> None:
        self._settings = settings
        self._skill_registry = skill_registry
        self._muse_adapter = muse_adapter
        self.blob_store = AiBlobStore(storage)
        self.event_store = InMemoryEventStore()
        self.checkpoint_manager = CheckpointManager()
        self.tool_registry = ToolRegistry()
        register_default_metuse_tools(self.tool_registry)
        self.approval_service = ApprovalService()
        self.context_manager = ContextManager()
        self.observability_sink = InMemoryObservabilitySink()

        self.provider_router = ProviderRouter()
        muse_provider = MuseProviderAdapter(muse_adapter, provider_name="meta_muse")
        self.provider_router.register_adapter(muse_provider, alias="meta_muse")
        mock_provider = MuseProviderAdapter(muse_adapter, provider_name="meta_muse_mock")
        self.provider_router.register_adapter(mock_provider, alias="meta_muse_mock")

        self._local_executor = LocalDurableExecutor(
            event_store=self.event_store,
            checkpoint_manager=self.checkpoint_manager,
            tool_registry=self.tool_registry,
            approval_service=self.approval_service,
            context_manager=self.context_manager,
            observability_sink=self.observability_sink,
            remote_verifier=InMemoryRemoteStateVerifier(),
            response_generator=self._generate_provider_response,
        )
        self.executor = VercelWorkflowExecutor(
            base_url=settings.vercel_workflow_base_url,
            api_token=settings.vercel_workflow_token.get_secret_value(),
            fallback_executor=self._local_executor,
        )

        self._lock = threading.Lock()
        self._sessions: dict[UUID, AiSessionRecord] = {}
        self._session_blobs: dict[UUID, list[str]] = {}
        self._tool_calls_by_id: dict[UUID, AiToolCallRecord] = {}
        self._session_artifacts: dict[UUID, list[AiArtifactRecord]] = {}
        self._workflow_events_by_idem: dict[tuple[UUID, UUID, str], AiEventRecord] = {}
        self._workflow_staged_tools: dict[tuple[UUID, UUID], list[dict[str, Any]]] = {}
        self._workflow_provider_by_idem: dict[tuple[UUID, UUID, str], dict[str, Any]] = {}
        self._workflow_tool_by_idem: dict[tuple[UUID, str], dict[str, Any]] = {}
        self._workflow_managed_approvals: set[UUID] = set()

    def _require_ctx(self, ctx: TenantContext, permission: str) -> tuple[UUID, UUID, RoleName]:
        if ctx.workspace_id is None or ctx.user_id is None or ctx.role_name is None:
            raise WorkspaceContextRequiredError("Active workspace context is required")
        require_permission(ctx.role_name, permission)
        return ctx.workspace_id, ctx.user_id, ctx.role_name

    def _require_durable_enabled(self) -> None:
        if not self._settings.ai_runtime_durable:
            raise ServiceUnavailableError(
                "Durable AI runtime is disabled (set AI_RUNTIME_DURABLE=true to enable)",
                code=ErrorCode.AI_RUNTIME_DISABLED,
            )

    def _get_session_scoped(self, session_id: UUID, *, workspace_id: UUID) -> AiSessionRecord:
        with self._lock:
            record = self._sessions.get(session_id)
        if record is None:
            raise NotFoundError(f"AI session '{session_id}' not found")
        if record.workspace_id != workspace_id:
            raise WorkspaceAccessDeniedError("AI session does not belong to the active workspace")
        return record

    def _sync_session_projection(self, session_id: UUID, *, workspace_id: UUID) -> AiSessionRecord:
        record = self._get_session_scoped(session_id, workspace_id=workspace_id)
        events = self.event_store.list_events(
            session_id, workspace_id=workspace_id, after_sequence=0, limit=10_000
        )
        projection = rebuild_session_projection(session_id, workspace_id, events)
        now = datetime.now(UTC)
        updated = record.model_copy(
            update={
                "status": projection.status,
                "last_sequence": projection.last_sequence,
                "active_turn_id": projection.active_turn_id,
                "last_checkpoint_id": projection.last_checkpoint_id,
                "last_activity_at": now,
                "updated_at": now,
            }
        )
        with self._lock:
            self._sessions[session_id] = updated
        return updated

    def _generate_provider_response(
        self,
        request: StartTurnRequest,
        tool_calls: list[AiToolCallRecord],
    ) -> tuple[str, dict[str, Any], dict[str, Any]]:
        """Invoke ProviderRouter for non-specialist durable turns."""
        provider_req = ProviderRequest(
            trace=TraceContext(
                tenant_id=request.tenant_id or request.workspace_id,
                workspace_id=request.workspace_id,
                client_id=request.client_id,
                session_id=request.session_id,
                turn_id=None,
            ),
            capability=MuseCapability.REASONING_STRUCTURED_OUTPUT.value,
            system_policy=(
                f"You are {self._settings.ai_persona_id} ({self._settings.ai_persona_version}), "
                "a multi-tenant approval-first social growth operations assistant."
            ),
            user_prompt=request.user_message,
            output_schema_id="metuse.writing_package.v1",
            policy=ProviderPolicy(
                primary_provider=request.provider or "meta_muse",
                allowed_providers=["meta_muse", "meta_muse_mock"],
                fallback_providers=["meta_muse_mock"],
            ),
            metadata={"topic": request.user_message[:120], **request.metadata},
        )
        result, _attempts = self.provider_router.invoke(provider_req)
        summary_text = str(
            result.content_json.get("content_brief")
            or result.content_json.get("summary")
            or f"Completed turn for: {request.user_message[:120]}"
        )
        artifact_payload: dict[str, Any] = {
            "artifact_type": "assistant_response",
            "schema_id": result.schema_version,
            "data": {
                **result.content_json,
                "tool_call_count": len(tool_calls),
            },
        }
        usage = {
            "provider": result.provider,
            "model": result.model,
            "input_units": result.input_units,
            "output_units": result.output_units,
            "estimated_cost_usd": str(result.estimated_cost_usd),
            "latency_ms": result.latency_ms,
        }
        return summary_text, artifact_payload, usage

    def create_session(
        self,
        ctx: TenantContext,
        *,
        client_id: UUID | None = None,
        project_id: UUID | None = None,
        title: str | None = None,
        persona_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> AiSessionRecord:
        self._require_durable_enabled()
        workspace_id, user_id, _ = self._require_ctx(ctx, "ai:write")
        now = datetime.now(UTC)
        session_record = AiSessionRecord(
            workspace_id=workspace_id,
            client_id=client_id,
            project_id=project_id,
            created_by_user_id=user_id,
            status=AiSessionStatus.ACTIVE,
            title=(title.strip() if title and title.strip() else "New Durable AI Session"),
            persona_id=(persona_id or self._settings.ai_persona_id),
            persona_version=self._settings.ai_persona_version,
            metadata=dict(metadata or {}),
            started_at=now,
            last_activity_at=now,
            created_at=now,
            updated_at=now,
        )
        with self._lock:
            self._sessions[session_record.id] = session_record
            self._session_blobs[session_record.id] = []
            self._session_artifacts[session_record.id] = []

        self.event_store.append_event(
            session_record.id,
            workspace_id=workspace_id,
            event_type=AiEventType.SESSION_CREATED,
            payload={
                "title": session_record.title,
                "persona_id": session_record.persona_id,
                "persona_version": session_record.persona_version,
            },
            source=AiEventSource.API,
        )
        return self._sync_session_projection(session_record.id, workspace_id=workspace_id)

    def list_sessions(self, ctx: TenantContext, *, limit: int = 50) -> list[AiSessionRecord]:
        self._require_durable_enabled()
        workspace_id, _, _ = self._require_ctx(ctx, "ai:read")
        bounded = max(1, min(int(limit), 100))
        with self._lock:
            rows = [s for s in self._sessions.values() if s.workspace_id == workspace_id]
        rows.sort(key=lambda s: s.last_activity_at, reverse=True)
        return rows[:bounded]

    def get_session_detail(self, ctx: TenantContext, *, session_id: UUID) -> SessionDetailOut:
        self._require_durable_enabled()
        workspace_id, _, _ = self._require_ctx(ctx, "ai:read")
        session_record = self._sync_session_projection(session_id, workspace_id=workspace_id)
        turns = self._local_executor.list_session_turns(session_id, workspace_id=workspace_id)
        approvals = self.approval_service.list_approvals(
            workspace_id=workspace_id, session_id=session_id
        )
        tool_calls: list[AiToolCallRecord] = []
        artifacts: list[AiArtifactRecord] = []
        with self._lock:
            artifacts.extend(self._session_artifacts.get(session_id, []))
        seen_art_ids = {a.id for a in artifacts}
        for turn in turns:
            tool_calls.extend(
                self._local_executor.get_turn_tool_calls(turn.id, workspace_id=workspace_id)
            )
            for art in self._local_executor.get_turn_artifacts(turn.id, workspace_id=workspace_id):
                if art.id not in seen_art_ids:
                    artifacts.append(art)
                    seen_art_ids.add(art.id)
        context = self.context_manager.get_context_reading(
            session_id,
            workspace_id=workspace_id,
            policy=session_record.memory_policy,
        )
        latest_cp = self.checkpoint_manager.get_latest_checkpoint(
            session_id, workspace_id=workspace_id
        )
        return SessionDetailOut(
            session=session_record,
            turns=turns,
            approvals=approvals,
            artifacts=artifacts,
            tool_calls=tool_calls,
            context=context,
            latest_checkpoint=latest_cp,
        )

    def submit_turn(
        self,
        ctx: TenantContext,
        *,
        session_id: UUID,
        message: str,
        idempotency_key: str | None = None,
        task_type: WorkerTaskType | None = None,
        tool_request: dict[str, Any] | None = None,
        constraints: dict[str, Any] | None = None,
    ) -> TurnSubmitOut:
        self._require_durable_enabled()
        workspace_id, user_id, role_name = self._require_ctx(ctx, "ai:write")
        session_record = self._get_session_scoped(session_id, workspace_id=workspace_id)
        idem = (idempotency_key or "").strip() or f"turn-{uuid4()}"

        # Offload large user input payloads to private tenant object storage
        _preview, blob_ref, _sha = self.blob_store.maybe_offload_payload(
            {"message": message, "constraints": constraints or {}},
            workspace_id=workspace_id,
            session_id=session_id,
            kind="turn_input",
            turn_id=uuid4(),
            inline_max_bytes=self._settings.ai_payload_inline_max_bytes,
        )
        if blob_ref is not None:
            with self._lock:
                self._session_blobs.setdefault(session_id, []).append(blob_ref.key)

        if task_type is not None:
            spec_result = execute_specialist_durable(
                task_type=task_type,
                workspace_id=workspace_id,
                session_id=session_id,
                client_id=session_record.client_id,
                actor_user_id=user_id,
                topic=message,
                brand_context={"brand_name": session_record.title or "Metuse Brand"},
                constraints=constraints or {},
                event_store=self.event_store,
                checkpoint_manager=self.checkpoint_manager,
                observability_sink=self.observability_sink,
                skill_registry=self._skill_registry,
                muse_adapter=self._muse_adapter,
            )
            now = datetime.now(UTC)
            specialist_turn = AiTurnRecord(
                id=spec_result.turn_id,
                session_id=session_id,
                workspace_id=workspace_id,
                turn_number=len(
                    self._local_executor.list_session_turns(session_id, workspace_id=workspace_id)
                )
                + 1,
                idempotency_key=idem,
                client_message={"text": message, "task_type": task_type.value},
                input_sha256=_sha,
                status=AiTurnStatus.SUCCEEDED,
                runtime_kind=AiRuntimeKind.MUSE,
                provider=spec_result.worker_result.usage.provider,
                model=spec_result.worker_result.usage.model,
                capability=task_type.value,
                workflow_run_id=f"specialist-{spec_result.turn_id}",
                attempt_count=1,
                started_at=now,
                completed_at=now,
                last_heartbeat_at=now,
                usage={
                    "provider": spec_result.worker_result.usage.provider,
                    "model": spec_result.worker_result.usage.model,
                    "input_units": spec_result.worker_result.usage.input_units,
                    "output_units": spec_result.worker_result.usage.output_units,
                    "estimated_cost_usd": str(spec_result.worker_result.usage.estimated_cost or 0),
                    "latency_ms": spec_result.latency_ms,
                },
                created_at=now,
                updated_at=now,
            )
            with self._lock:
                self._session_artifacts.setdefault(session_id, []).append(
                    spec_result.artifact_record
                )
            updated_session = self._sync_session_projection(session_id, workspace_id=workspace_id)
            return TurnSubmitOut(
                turn=specialist_turn,
                events=spec_result.events,
                session=updated_session,
                pending_approval=None,
                artifact=spec_result.artifact_record,
            )

        tool_requests: list[TurnToolRequest] = []
        if tool_request is not None:
            if not self._settings.ai_runtime_tools:
                raise ServiceUnavailableError(
                    "Durable AI tool execution is disabled (set AI_RUNTIME_TOOLS=true)",
                    code=ErrorCode.AI_TOOL_NOT_ALLOWED,
                )
            tool_name = str(tool_request.get("tool_name") or "").strip()
            raw_args = tool_request.get("arguments")
            tool_args: dict[str, Any] = raw_args if isinstance(raw_args, dict) else {}
            tool_idem = str(tool_request.get("idempotency_key") or f"{idem}:tool:0")
            raw_scopes = tool_request.get("granted_scopes")
            if isinstance(raw_scopes, list) and raw_scopes:
                scopes = [AiToolScope(str(s)) for s in raw_scopes]
            else:
                scopes = list(_ROLE_DEFAULT_TOOL_SCOPES.get(role_name, ()))
            tool_requests.append(
                TurnToolRequest(
                    tool_name=tool_name,
                    arguments=tool_args,
                    idempotency_key=tool_idem,
                    granted_scopes=scopes,
                    target=(
                        str(tool_request["target"])
                        if tool_request.get("target") is not None
                        else None
                    ),
                )
            )

        req = StartTurnRequest(
            session_id=session_id,
            workspace_id=workspace_id,
            client_id=session_record.client_id,
            actor_user_id=user_id,
            idempotency_key=idem,
            user_message=message,
            tool_requests=tool_requests,
            runtime_kind=AiRuntimeKind.MUSE,
            provider=session_record.provider_policy.primary_provider,
            model=session_record.provider_policy.primary_model or "muse-mock-v1",
            memory_policy=session_record.memory_policy,
            metadata=dict(constraints or {}),
        )
        result: TurnExecutionResult = self.executor.start_turn(req)
        with self._lock:
            for call in result.tool_calls:
                self._tool_calls_by_id[call.id] = call
            for art in result.artifacts:
                self._session_artifacts.setdefault(session_id, []).append(art)

        updated_session = self._sync_session_projection(session_id, workspace_id=workspace_id)
        return TurnSubmitOut(
            turn=result.turn,
            events=result.events,
            session=updated_session,
            pending_approval=result.pending_approval,
            artifact=result.artifacts[0] if result.artifacts else None,
        )

    def interrupt_session(
        self,
        ctx: TenantContext,
        *,
        session_id: UUID,
        reason: str = "interrupted_by_user",
    ) -> AiSessionRecord:
        self._require_durable_enabled()
        workspace_id, _, _ = self._require_ctx(ctx, "ai:write")
        self._get_session_scoped(session_id, workspace_id=workspace_id)
        turns = self._local_executor.list_session_turns(session_id, workspace_id=workspace_id)
        if turns:
            self.executor.interrupt_turn(
                session_id, turns[-1].id, workspace_id=workspace_id, reason=reason
            )
        return self._sync_session_projection(session_id, workspace_id=workspace_id)

    def resume_session(
        self,
        ctx: TenantContext,
        *,
        session_id: UUID,
        turn_id: UUID | None = None,
    ) -> ResumeSessionOut:
        self._require_durable_enabled()
        workspace_id, user_id, _ = self._require_ctx(ctx, "ai:write")
        self._get_session_scoped(session_id, workspace_id=workspace_id)
        if turn_id is not None:
            result = self.executor.retry_turn(session_id, turn_id, workspace_id=workspace_id)
        else:
            result = self.executor.resume_session(
                session_id, workspace_id=workspace_id, actor_user_id=user_id
            )
        updated_session = self._sync_session_projection(session_id, workspace_id=workspace_id)
        return ResumeSessionOut(
            session=updated_session,
            turn=result.turn,
            events=result.events,
        )

    def compact_session(self, ctx: TenantContext, *, session_id: UUID) -> CompactSessionOut:
        self._require_durable_enabled()
        workspace_id, _, _ = self._require_ctx(ctx, "ai:write")
        session_record = self._get_session_scoped(session_id, workspace_id=workspace_id)
        cp, summary = self.context_manager.compact_session(
            session_id,
            workspace_id=workspace_id,
            policy=session_record.memory_policy,
            checkpoint_manager=self.checkpoint_manager,
            sequence=self.event_store.get_last_sequence(session_id, workspace_id=workspace_id) + 1,
        )
        self.event_store.append_event(
            session_id,
            workspace_id=workspace_id,
            event_type=AiEventType.CONTEXT_COMPACTED,
            payload={
                "checkpoint_id": str(cp.id),
                "summary_preview": summary[:200],
            },
            source=AiEventSource.WORKFLOW,
        )
        self._sync_session_projection(session_id, workspace_id=workspace_id)
        reading = self.context_manager.get_context_reading(
            session_id,
            workspace_id=workspace_id,
            policy=session_record.memory_policy,
        )
        return CompactSessionOut(checkpoint=cp, summary=summary, context=reading)

    def replay_events(
        self,
        ctx: TenantContext,
        *,
        session_id: UUID,
        after_sequence: int = 0,
        visibility: AiVisibility | None = None,
        limit: int = 500,
    ) -> EventReplayOut:
        self._require_durable_enabled()
        workspace_id, _, _ = self._require_ctx(ctx, "ai:read")
        self._get_session_scoped(session_id, workspace_id=workspace_id)
        events = self.event_store.list_events(
            session_id,
            workspace_id=workspace_id,
            after_sequence=max(0, after_sequence),
            visibility=visibility,
            limit=max(1, min(limit, 1000)),
        )
        last_seq = self.event_store.get_last_sequence(session_id, workspace_id=workspace_id)
        has_gap = detect_gap(events, expected_after=max(0, after_sequence))
        return EventReplayOut(events=events, last_sequence=last_seq, has_gap=has_gap)

    def list_checkpoints(self, ctx: TenantContext, *, session_id: UUID) -> list[AiCheckpointRecord]:
        self._require_durable_enabled()
        workspace_id, _, _ = self._require_ctx(ctx, "ai:read")
        self._get_session_scoped(session_id, workspace_id=workspace_id)
        return self.checkpoint_manager.list_checkpoints(session_id, workspace_id=workspace_id)

    def get_context(self, ctx: TenantContext, *, session_id: UUID) -> ContextReading:
        self._require_durable_enabled()
        workspace_id, _, _ = self._require_ctx(ctx, "ai:read")
        session_record = self._get_session_scoped(session_id, workspace_id=workspace_id)
        return self.context_manager.get_context_reading(
            session_id,
            workspace_id=workspace_id,
            policy=session_record.memory_policy,
        )

    def resolve_approval(
        self,
        ctx: TenantContext,
        *,
        approval_id: UUID,
        decision: Literal["approved", "rejected"],
        review_notes: str | None = None,
        expected_subject_sha256: str | None = None,
    ) -> ApprovalResolveOut:
        self._require_durable_enabled()
        workspace_id, user_id, role_name = self._require_ctx(ctx, "ai:approve")
        with self._lock:
            is_workflow_approval = approval_id in self._workflow_managed_approvals

        if is_workflow_approval and not self.executor.is_remote_enabled:
            approval = self.approval_service.resolve_approval(
                approval_id,
                workspace_id=workspace_id,
                reviewer_user_id=user_id,
                reviewer_role=role_name,
                decision=decision,
                review_notes=review_notes,
                expected_subject_sha256=expected_subject_sha256,
            )
            evt = self.event_store.append_event(
                approval.session_id,
                workspace_id=workspace_id,
                turn_id=approval.turn_id,
                event_type=AiEventType.APPROVAL_RESOLVED,
                payload={
                    "approval_id": str(approval.id),
                    "decision": decision,
                    "status": approval.status.value,
                    "reviewer_user_id": str(user_id),
                    "subject_sha256": approval.subject_sha256,
                },
                source=AiEventSource.APPROVAL,
            )
            updated_session = self._sync_session_projection(
                approval.session_id, workspace_id=workspace_id
            )
            return ApprovalResolveOut(
                approval=approval,
                resumed_session=updated_session,
                events=[evt],
            )

        if self.executor.is_remote_enabled:
            self.approval_service.resolve_approval(
                approval_id,
                workspace_id=workspace_id,
                reviewer_user_id=user_id,
                reviewer_role=role_name,
                decision=decision,
                review_notes=review_notes,
                expected_subject_sha256=expected_subject_sha256,
            )

        result = self.executor.resolve_approval_and_resume(
            approval_id,
            workspace_id=workspace_id,
            reviewer_user_id=user_id,
            reviewer_role=role_name,
            decision=decision,
            review_notes=review_notes,
            expected_subject_sha256=expected_subject_sha256,
        )
        approval = self.approval_service.get_approval(approval_id, workspace_id=workspace_id)
        updated_session = self._sync_session_projection(
            approval.session_id, workspace_id=workspace_id
        )
        return ApprovalResolveOut(
            approval=approval,
            resumed_session=updated_session,
            events=result.events,
        )

    def _record_session_blob(self, session_id: UUID, key: str) -> None:
        with self._lock:
            keys = self._session_blobs.setdefault(session_id, [])
            if key not in keys:
                keys.append(key)

    def workflow_persist_event(
        self,
        *,
        workspace_id: UUID,
        session_id: UUID,
        event_type: AiEventType,
        source: AiEventSource,
        visibility: AiVisibility,
        payload: dict[str, Any],
        idempotency_key: str,
        turn_id: UUID | None = None,
        payload_blob_ref: str | None = None,
    ) -> AiEventRecord:
        """Idempotently persist an event emitted by an authorized Vercel Workflow step."""
        self._require_durable_enabled()
        self._get_session_scoped(session_id, workspace_id=workspace_id)
        idem = idempotency_key.strip()
        if not idem:
            raise BadRequestError("Idempotency-Key is required for workflow event persistence")

        cache_key = (workspace_id, session_id, idem)
        with self._lock:
            existing = self._workflow_events_by_idem.get(cache_key)
        if existing is not None:
            return existing

        event = self.event_store.append_event(
            session_id,
            workspace_id=workspace_id,
            turn_id=turn_id,
            event_type=event_type,
            source=source,
            visibility=visibility,
            payload=payload,
            payload_blob_ref=payload_blob_ref,
        )
        with self._lock:
            self._workflow_events_by_idem[cache_key] = event
        self._sync_session_projection(session_id, workspace_id=workspace_id)
        return event

    def workflow_stage_turn_input(
        self,
        *,
        workspace_id: UUID,
        session_id: UUID,
        turn_id: UUID,
        user_message: str,
        tool_requests: list[dict[str, Any]] | None = None,
        constraints: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Stage immutable prompt and planned-tool BlobRefs in private object storage."""
        self._require_durable_enabled()
        self._get_session_scoped(session_id, workspace_id=workspace_id)

        prompt_payload = {
            "user_message": user_message,
            "constraints": dict(constraints or {}),
        }
        prompt_blob = self.blob_store.write_json_blob(
            workspace_id=workspace_id,
            session_id=session_id,
            turn_id=turn_id,
            kind="turn_input",
            payload=prompt_payload,
            retention_class=AiRetentionClass.TRANSIENT_PAYLOAD,
        )
        self._record_session_blob(session_id, prompt_blob.key)

        planned_tools: list[dict[str, Any]] = []
        for idx, raw_tool in enumerate(tool_requests or []):
            tc_id = UUID(str(raw_tool.get("tool_call_id") or uuid4()))
            t_name = str(raw_tool.get("tool_name") or "").strip()
            t_ver = str(raw_tool.get("tool_version") or "1.0.0").strip()
            raw_scopes = raw_tool.get("requested_scope") or []
            scopes = [AiToolScope(str(s)).value for s in raw_scopes]
            raw_args = raw_tool.get("arguments")
            args: dict[str, Any] = dict(raw_args) if isinstance(raw_args, dict) else {}
            t_idem = str(raw_tool.get("idempotency_key") or f"turn-{turn_id}:tool:{idx}")

            tool_blob = self.blob_store.write_json_blob(
                workspace_id=workspace_id,
                session_id=session_id,
                turn_id=turn_id,
                kind="turn_input",
                payload={"tool_name": t_name, "arguments": args},
                retention_class=AiRetentionClass.TRANSIENT_PAYLOAD,
            )
            self._record_session_blob(session_id, tool_blob.key)
            planned_tools.append(
                {
                    "toolCallId": str(tc_id),
                    "toolName": t_name,
                    "toolVersion": t_ver,
                    "requestedScope": scopes,
                    "inputBlobRef": tool_blob.model_dump(mode="json"),
                    "inputSha256": tool_blob.sha256,
                    "idempotencyKey": t_idem,
                }
            )

        with self._lock:
            self._workflow_staged_tools[(workspace_id, turn_id)] = list(planned_tools)

        return {
            "session_id": str(session_id),
            "turn_id": str(turn_id),
            "prompt_blob_ref": prompt_blob.model_dump(mode="json"),
            "request_sha256": prompt_blob.sha256,
            "planned_tools": planned_tools,
        }

    def workflow_provider_call(
        self,
        *,
        workspace_id: UUID,
        session_id: UUID,
        turn_id: UUID,
        capability: str,
        output_schema_id: str,
        prompt_version: str,
        prompt_blob_ref: BlobRef,
        request_sha256: str,
        idempotency_key: str,
        primary_provider: str = "meta_muse",
        primary_model: str | None = None,
        is_approved_external_action: bool = False,
        workflow_run_id: str | None = None,
    ) -> dict[str, Any]:
        """Execute a tenant-verified provider call from a Vercel Workflow step via BlobRefs."""
        self._require_durable_enabled()
        session_record = self._get_session_scoped(session_id, workspace_id=workspace_id)
        idem = idempotency_key.strip()
        if not idem:
            raise BadRequestError("Idempotency-Key is required for workflow provider calls")

        cache_key = (workspace_id, session_id, idem)
        with self._lock:
            cached = self._workflow_provider_by_idem.get(cache_key)
        if cached is not None:
            return cached

        raw_prompt = self.blob_store.read_and_verify_blob(
            prompt_blob_ref.key,
            workspace_id=workspace_id,
            expected_sha256=prompt_blob_ref.sha256,
            session_id=session_id,
        )
        parsed_prompt = json.loads(raw_prompt.decode("utf-8"))
        user_prompt = (
            str(parsed_prompt.get("user_message") or "")
            if isinstance(parsed_prompt, dict)
            else str(parsed_prompt)
        )

        policy = session_record.provider_policy.model_copy(
            update={
                "primary_provider": primary_provider
                or session_record.provider_policy.primary_provider,
                "primary_model": primary_model or session_record.provider_policy.primary_model,
            }
        )
        if not policy.fallback_providers and "meta_muse_mock" in policy.allowed_providers:
            policy = policy.model_copy(update={"fallback_providers": ["meta_muse_mock"]})

        provider_req = ProviderRequest(
            trace=TraceContext(
                tenant_id=workspace_id,
                workspace_id=workspace_id,
                client_id=session_record.client_id,
                session_id=session_id,
                turn_id=turn_id,
                run_id=workflow_run_id,
            ),
            capability=capability or MuseCapability.REASONING_STRUCTURED_OUTPUT.value,
            system_policy=(
                f"You are {session_record.persona_id} ({session_record.persona_version}), "
                "a multi-tenant approval-first social growth operations assistant."
            ),
            user_prompt=user_prompt or f"Turn {turn_id}",
            output_schema_id=output_schema_id,
            prompt_version=prompt_version,
            policy=policy,
            is_approved_external_action=is_approved_external_action,
            metadata={"request_sha256": request_sha256},
        )
        result, _attempts = self.provider_router.invoke(provider_req)

        response_blob = self.blob_store.write_json_blob(
            workspace_id=workspace_id,
            session_id=session_id,
            turn_id=turn_id,
            kind="turn_output",
            payload=result.content_json,
            retention_class=AiRetentionClass.ARTIFACT,
        )
        self._record_session_blob(session_id, response_blob.key)

        artifact_id = uuid4()
        artifact_blob = self.blob_store.write_json_blob(
            workspace_id=workspace_id,
            session_id=session_id,
            artifact_id=artifact_id,
            kind="artifact",
            payload={
                "artifact_type": "assistant_response",
                "schema_id": result.schema_version,
                "data": result.content_json,
            },
            retention_class=AiRetentionClass.ARTIFACT,
        )
        self._record_session_blob(session_id, artifact_blob.key)
        artifact_rec = AiArtifactRecord(
            id=artifact_id,
            workspace_id=workspace_id,
            session_id=session_id,
            turn_id=turn_id,
            artifact_type="assistant_response",
            schema_id=result.schema_version,
            data=result.content_json,
            blob_ref=f"{artifact_blob.bucket}/{artifact_blob.key}",
            content_sha256=artifact_blob.sha256,
            status=AiArtifactStatus.VALIDATED,
        )
        with self._lock:
            self._session_artifacts.setdefault(session_id, []).append(artifact_rec)
            planned_tools = list(self._workflow_staged_tools.get((workspace_id, turn_id), []))

        summary_text = str(
            result.content_json.get("content_brief")
            or result.content_json.get("summary")
            or f"Completed turn for: {user_prompt[:120]}"
        )
        response_payload: dict[str, Any] = {
            "provider": result.provider,
            "model": result.model,
            "capability": capability,
            "response_blob_ref": response_blob.model_dump(mode="json"),
            "response_sha256": response_blob.sha256,
            "assistant_summary": summary_text,
            "input_units": result.input_units,
            "output_units": result.output_units,
            "estimated_cost_usd": str(result.estimated_cost_usd),
            "latency_ms": result.latency_ms,
            "provider_state_ref": result.provider_state_ref,
            "planned_tools": planned_tools,
            "artifact_ref": {
                "artifactType": artifact_rec.artifact_type,
                "schemaId": artifact_rec.schema_id,
                "blobRef": artifact_blob.model_dump(mode="json"),
                "contentSha256": artifact_blob.sha256,
            },
        }
        with self._lock:
            self._workflow_provider_by_idem[cache_key] = response_payload
        return response_payload

    def workflow_execute_tool(
        self,
        *,
        workspace_id: UUID,
        session_id: UUID,
        turn_id: UUID,
        tool_call_id: UUID,
        tool_name: str,
        tool_version: str,
        requested_scope: list[AiToolScope],
        input_blob_ref: BlobRef,
        input_sha256: str,
        idempotency_key: str,
        approval_id: UUID | None = None,
        approved_subject_sha256: str | None = None,
    ) -> dict[str, Any]:
        """Execute an allowlisted tool from a Vercel Workflow step with exact-hash approval."""
        self._require_durable_enabled()
        if not self._settings.ai_runtime_tools:
            raise ServiceUnavailableError(
                "Durable AI tool execution is disabled (set AI_RUNTIME_TOOLS=true)",
                code=ErrorCode.AI_TOOL_NOT_ALLOWED,
            )
        session_record = self._get_session_scoped(session_id, workspace_id=workspace_id)
        idem = idempotency_key.strip()
        if not idem:
            raise BadRequestError("Idempotency-Key is required for workflow tool execution")

        if input_blob_ref.sha256 != input_sha256:
            raise BadRequestError("input_blob_ref.sha256 does not match input_sha256")

        with self._lock:
            cached = self._workflow_tool_by_idem.get((workspace_id, idem))
            existing_call = self._tool_calls_by_id.get(tool_call_id)
        if cached is not None:
            return cached
        if existing_call is not None and existing_call.status == AiToolCallStatus.CANCELLED:
            return {
                "status": "cancelled",
                "tool_call_id": str(tool_call_id),
                "reason": "Tool call was cancelled by operator.",
            }

        raw_input = self.blob_store.read_and_verify_blob(
            input_blob_ref.key,
            workspace_id=workspace_id,
            expected_sha256=input_blob_ref.sha256,
            session_id=session_id,
        )
        parsed_input = json.loads(raw_input.decode("utf-8"))
        args: dict[str, Any] = {}
        if isinstance(parsed_input, dict):
            nested_args = parsed_input.get("arguments")
            args = dict(nested_args) if isinstance(nested_args, dict) else dict(parsed_input)

        invocation = ToolInvocation(
            tool_name=tool_name,
            arguments=args,
            idempotency_key=f"{tool_call_id}:{tool_name}",
            workspace_id=workspace_id,
            client_id=session_record.client_id,
            session_id=session_id,
            turn_id=turn_id,
            actor_user_id=session_record.created_by_user_id,
            granted_scopes=requested_scope,
        )
        decision = self.tool_registry.evaluate_policy(invocation)
        if not decision.allowed:
            return {
                "status": "denied",
                "tool_call_id": str(tool_call_id),
                "reason": decision.reason,
            }

        resolved_approval: AiApprovalRecord | None = None
        if decision.requires_approval and self._settings.ai_runtime_approvals:
            subject_sha = decision.subject_sha256 or compute_sha256(args)
            req_meta = decision.approval_requirement
            approval_type = (
                req_meta.approval_type
                if req_meta and req_meta.approval_type is not None
                else AiApprovalType.EXTERNAL_WRITE
            )
            required_perm = req_meta.required_permission if req_meta else "ai:approve"
            ttl_sec = req_meta.ttl_seconds if req_meta else 3600

            if approval_id is None:
                existing_pending = [
                    a
                    for a in self.approval_service.list_approvals(
                        workspace_id=workspace_id,
                        session_id=session_id,
                        status=AiApprovalStatus.PENDING,
                    )
                    if a.tool_call_id == tool_call_id
                ]
                if existing_pending:
                    pending = existing_pending[0]
                else:
                    pending = self.approval_service.request_approval(
                        workspace_id=workspace_id,
                        session_id=session_id,
                        turn_id=turn_id,
                        tool_call_id=tool_call_id,
                        approval_type=approval_type,
                        subject_sha256=subject_sha,
                        requested_by_user_id=session_record.created_by_user_id,
                        required_permission=required_perm,
                        scope={"tool_name": tool_name, "tool_version": tool_version},
                        ttl_seconds=ttl_sec,
                    )
                    with self._lock:
                        self._workflow_managed_approvals.add(pending.id)

                pending_out: dict[str, Any] = {
                    "status": "approval_required",
                    "tool_call_id": str(tool_call_id),
                    "approval_id": str(pending.id),
                    "approval_type": pending.approval_type.value,
                    "required_permission": pending.required_permission,
                    "subject_sha256": pending.subject_sha256,
                    "expires_at": pending.expires_at.isoformat(),
                }
                with self._lock:
                    self._workflow_tool_by_idem[(workspace_id, idem)] = pending_out
                return pending_out

            resolved_approval = self.approval_service.get_approval(
                approval_id, workspace_id=workspace_id
            )
            if (
                approved_subject_sha256 is not None
                and approved_subject_sha256 != resolved_approval.subject_sha256
            ) or resolved_approval.subject_sha256 != subject_sha:
                raise ConflictError(
                    "Approved subject SHA-256 does not match the tool invocation subject",
                    code=ErrorCode.AI_APPROVAL_SUBJECT_MISMATCH,
                    details={
                        "approval_id": str(approval_id),
                        "expected_subject_sha256": subject_sha,
                    },
                )
            if resolved_approval.status == AiApprovalStatus.REJECTED:
                return {
                    "status": "denied",
                    "tool_call_id": str(tool_call_id),
                    "reason": resolved_approval.review_notes or "Approval rejected by reviewer.",
                }
            if resolved_approval.status != AiApprovalStatus.APPROVED:
                raise PermissionDeniedError(
                    f"Approval '{approval_id}' is not approved "
                    f"(status={resolved_approval.status.value})",
                    code=ErrorCode.AI_APPROVAL_REQUIRED,
                )

        executed = self.tool_registry.execute(invocation, approval=resolved_approval)
        result_payload = executed.result_preview or {"status": "ok"}
        result_blob = self.blob_store.write_json_blob(
            workspace_id=workspace_id,
            session_id=session_id,
            turn_id=turn_id,
            kind="turn_output",
            payload=result_payload,
            retention_class=AiRetentionClass.TRANSIENT_PAYLOAD,
        )
        self._record_session_blob(session_id, result_blob.key)

        stored_call = executed.model_copy(
            update={
                "id": tool_call_id,
                "result_blob_ref": f"{result_blob.bucket}/{result_blob.key}",
                "result_sha256": result_blob.sha256,
            }
        )
        with self._lock:
            self._tool_calls_by_id[tool_call_id] = stored_call

        succeeded_out: dict[str, Any] = {
            "status": "succeeded",
            "tool_call_id": str(tool_call_id),
            "result_blob_ref": result_blob.model_dump(mode="json"),
            "result_sha256": result_blob.sha256,
            "redacted_preview": result_payload,
        }
        with self._lock:
            self._workflow_tool_by_idem[(workspace_id, idem)] = succeeded_out
        return succeeded_out

    def cancel_tool_call(
        self,
        ctx: TenantContext,
        *,
        tool_call_id: UUID,
        reason: str = "cancelled_by_operator",
    ) -> AiToolCallRecord:
        self._require_durable_enabled()
        workspace_id, _, _ = self._require_ctx(ctx, "ai:write")
        with self._lock:
            record = self._tool_calls_by_id.get(tool_call_id)
        if record is None:
            raise NotFoundError(f"Tool call '{tool_call_id}' not found")
        if record.workspace_id != workspace_id:
            raise WorkspaceAccessDeniedError("Tool call does not belong to the active workspace")
        if record.status == AiToolCallStatus.SUCCEEDED:
            raise ConflictError(
                "Completed tool call cannot be cancelled",
                code=ErrorCode.INVALID_STATE_TRANSITION,
            )
        cancelled = record.model_copy(
            update={
                "status": AiToolCallStatus.CANCELLED,
                "completed_at": datetime.now(UTC),
                "result_preview": {"cancelled": True, "reason": reason},
            }
        )
        with self._lock:
            self._tool_calls_by_id[tool_call_id] = cancelled
        return cancelled

    def create_blob_download_url(
        self,
        ctx: TenantContext,
        *,
        session_id: UUID,
        blob_key: str,
        download_filename: str | None = None,
    ) -> PresignedDownloadUrl:
        self._require_durable_enabled()
        workspace_id, _, _ = self._require_ctx(ctx, "ai:read")
        self._get_session_scoped(session_id, workspace_id=workspace_id)
        return self.blob_store.create_authorized_download_url(
            blob_key,
            workspace_id=workspace_id,
            session_id=session_id,
            expires_in=300,
            download_filename=download_filename,
        )

    def delete_session(self, ctx: TenantContext, *, session_id: UUID) -> dict[str, Any]:
        self._require_durable_enabled()
        workspace_id, _, _ = self._require_ctx(ctx, "ai:write")
        record = self._get_session_scoped(session_id, workspace_id=workspace_id)
        with self._lock:
            blob_keys = list(self._session_blobs.pop(session_id, []))
        deleted_blobs = self.blob_store.delete_session_blobs(
            blob_keys, workspace_id=workspace_id, session_id=session_id
        )
        self.event_store.append_event(
            session_id,
            workspace_id=workspace_id,
            event_type=AiEventType.SESSION_DELETED,
            payload={"deleted_blobs": deleted_blobs},
            source=AiEventSource.API,
        )
        now = datetime.now(UTC)
        archived = record.model_copy(
            update={
                "status": AiSessionStatus.ARCHIVED,
                "archived_at": now,
                "updated_at": now,
            }
        )
        with self._lock:
            self._sessions[session_id] = archived
        return {
            "session_id": str(session_id),
            "status": archived.status.value,
            "deleted_blobs": deleted_blobs,
        }

    def get_operator_health(self, ctx: TenantContext) -> OperatorHealthOut:
        workspace_id, _, _ = self._require_ctx(ctx, "ai:read")
        recovered = self.executor.scan_stale_turns(
            heartbeat_timeout_seconds=self._settings.ai_stale_turn_heartbeat_seconds
        )
        with self._lock:
            active_count = sum(
                1
                for s in self._sessions.values()
                if s.workspace_id == workspace_id and s.status == AiSessionStatus.ACTIVE
            )
        providers = [
            self.provider_router.catalog.get_health(name)
            for name in ("meta_muse", "meta_muse_mock")
        ]
        return OperatorHealthOut(
            durable_enabled=self._settings.ai_runtime_durable,
            tools_enabled=self._settings.ai_runtime_tools,
            approvals_enabled=self._settings.ai_runtime_approvals,
            providers=providers,
            active_sessions=active_count,
            stale_turns_recovered=len(recovered),
            recorded_spans=len(self.observability_sink.list_spans()),
        )
