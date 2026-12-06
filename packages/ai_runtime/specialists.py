"""Durable child-workflow bridge for specialist workers, parity checks, and campaigns."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

from packages.ai_core.contracts import (
    MediaPlanArtifact,
    SeoAeoPackageArtifact,
    WorkerJobEnvelope,
    WorkerResult,
    WritingPackageArtifact,
)
from packages.ai_runtime.approvals import ApprovalService
from packages.ai_runtime.checkpoints import CheckpointManager, CheckpointState
from packages.ai_runtime.contracts import (
    AiApprovalRecord,
    AiArtifactRecord,
    AiEventRecord,
    SessionProjection,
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
from packages.muse_adapter import MockMuseAdapter, MuseAdapter
from packages.shared.enums import (
    AiApprovalType,
    AiArtifactStatus,
    AiCheckpointType,
    AiEventSource,
    AiEventType,
    WorkerTaskType,
)
from packages.skill_runtime import SkillRegistry, route_task
from workers.media_pack import run_media_pack_worker
from workers.research import run_research_worker
from workers.writing_seo_aeo import run_writing_seo_aeo_worker


class SpecialistRunResult(BaseModel):
    """Output of executing a specialist worker inside a durable runtime turn."""

    model_config = ConfigDict(extra="forbid")

    task_type: WorkerTaskType
    session_id: UUID
    turn_id: UUID
    worker_result: WorkerResult
    artifact_record: AiArtifactRecord
    events: list[AiEventRecord] = Field(default_factory=list)
    latency_ms: int = Field(ge=0)
    prompt_version: str
    skill_id: str
    skill_version: str


class ParityReport(BaseModel):
    """Comparison report verifying dual-run equivalence between legacy and durable execution."""

    model_config = ConfigDict(extra="forbid")

    task_type: WorkerTaskType
    is_equivalent: bool
    legacy_schema_id: str
    durable_schema_id: str
    legacy_content_sha256: str
    durable_content_sha256: str
    differences: list[str] = Field(default_factory=list)
    legacy_usage: dict[str, Any] = Field(default_factory=dict)
    durable_usage: dict[str, Any] = Field(default_factory=dict)


class CampaignWorkflowResult(BaseModel):
    """End-to-end parent campaign orchestration result across linked specialist child steps."""

    model_config = ConfigDict(extra="forbid")

    parent_session_id: UUID
    workspace_id: UUID
    research: SpecialistRunResult
    writing: SpecialistRunResult
    seo_aeo: SpecialistRunResult
    media_plan: SpecialistRunResult
    review_approval: AiApprovalRecord
    projection: SessionProjection


def _run_legacy_specialist(
    *,
    task_type: WorkerTaskType,
    envelope: WorkerJobEnvelope,
    topic: str,
    brand_context: dict[str, Any],
    skill_registry: SkillRegistry,
    muse_adapter: MuseAdapter,
) -> tuple[WorkerResult, BaseModel, int, str]:
    """Execute the underlying Phase 2 synchronous specialist worker and return validated model."""
    skill_doc = skill_registry.get_skill(envelope.skill_id, version=envelope.skill_version)

    if task_type == WorkerTaskType.RESEARCH:
        worker_result, report_model, latency_ms, prompt_version = run_research_worker(
            envelope=envelope,
            topic=topic,
            brand_context=brand_context,
            skill_doc=skill_doc,
            muse_adapter=muse_adapter,
        )
        return worker_result, report_model, latency_ms, prompt_version

    if task_type in {WorkerTaskType.WRITING, WorkerTaskType.SEO_AEO}:
        worker_result, latency_ms, prompt_version = run_writing_seo_aeo_worker(
            envelope=envelope,
            topic=topic,
            brand_context=brand_context,
            skill_doc=skill_doc,
            muse_adapter=muse_adapter,
        )
        raw_data = worker_result.artifacts[0].data
        validated: BaseModel = (
            SeoAeoPackageArtifact.model_validate(raw_data)
            if task_type == WorkerTaskType.SEO_AEO
            else WritingPackageArtifact.model_validate(raw_data)
        )
        return worker_result, validated, latency_ms, prompt_version

    worker_result, latency_ms, prompt_version = run_media_pack_worker(
        envelope=envelope,
        topic=topic,
        brand_context=brand_context,
        skill_doc=skill_doc,
        muse_adapter=muse_adapter,
    )
    media_model = MediaPlanArtifact.model_validate(worker_result.artifacts[0].data)
    return worker_result, media_model, latency_ms, prompt_version


def execute_specialist_durable(
    *,
    task_type: WorkerTaskType | str,
    workspace_id: UUID,
    session_id: UUID,
    actor_user_id: UUID,
    topic: str,
    brand_context: dict[str, Any],
    client_id: UUID | None = None,
    constraints: dict[str, Any] | None = None,
    turn_id: UUID | None = None,
    event_store: EventStore | None = None,
    checkpoint_manager: CheckpointManager | None = None,
    observability_sink: ObservabilitySink | None = None,
    muse_adapter: MuseAdapter | None = None,
    skill_registry: SkillRegistry | None = None,
) -> SpecialistRunResult:
    """Execute a specialist worker inside a durable session/turn, emitting artifacts and usage."""
    route = route_task(task_type)
    resolved_turn_id = turn_id or uuid4()
    store: EventStore = event_store or InMemoryEventStore()
    checkpoints: CheckpointManager = checkpoint_manager or CheckpointManager()
    sink: ObservabilitySink = observability_sink or InMemoryObservabilitySink()
    adapter: MuseAdapter = muse_adapter or MockMuseAdapter()
    registry: SkillRegistry = skill_registry or SkillRegistry()

    envelope = WorkerJobEnvelope(
        job_id=resolved_turn_id,
        workspace_id=workspace_id,
        client_id=client_id,
        actor_user_id=actor_user_id,
        task_type=route.task_type,
        skill_id=route.skill_id,
        skill_version=route.skill_version,
        constraints=dict(constraints or {}),
        requested_output_schema=route.requested_output_schema,
    )

    emitted_events: list[AiEventRecord] = []
    emitted_events.append(
        store.append_event(
            session_id,
            workspace_id=workspace_id,
            turn_id=resolved_turn_id,
            event_type=AiEventType.TURN_QUEUED,
            payload={
                "specialist": route.worker_name,
                "task_type": route.task_type.value,
                "skill_id": route.skill_id,
                "skill_version": route.skill_version,
                "topic": topic,
            },
            source=AiEventSource.WORKFLOW,
        )
    )
    emitted_events.append(
        store.append_event(
            session_id,
            workspace_id=workspace_id,
            turn_id=resolved_turn_id,
            event_type=AiEventType.TURN_STARTED,
            payload={"specialist": route.worker_name, "task_type": route.task_type.value},
            source=AiEventSource.WORKFLOW,
        )
    )

    start_cp = checkpoints.create_checkpoint(
        session_id=session_id,
        workspace_id=workspace_id,
        turn_id=resolved_turn_id,
        sequence=store.get_last_sequence(session_id, workspace_id=workspace_id),
        checkpoint_type=AiCheckpointType.TURN_START,
        state=CheckpointState(
            current_plan=[f"specialist:{route.task_type.value}"],
            metadata={"skill_id": route.skill_id, "skill_version": route.skill_version},
        ),
    )
    emitted_events.append(
        store.append_event(
            session_id,
            workspace_id=workspace_id,
            turn_id=resolved_turn_id,
            event_type=AiEventType.CHECKPOINT_CREATED,
            payload={
                "checkpoint_id": str(start_cp.id),
                "checkpoint_type": AiCheckpointType.TURN_START.value,
                "state_sha256": start_cp.state_sha256,
            },
            source=AiEventSource.WORKFLOW,
        )
    )

    worker_result, validated_model, latency_ms, prompt_version = _run_legacy_specialist(
        task_type=route.task_type,
        envelope=envelope,
        topic=topic,
        brand_context=brand_context,
        skill_registry=registry,
        muse_adapter=adapter,
    )

    primary_artifact = worker_result.artifacts[0]
    validated_dict = validated_model.model_dump(mode="json")
    artifact_record = AiArtifactRecord(
        workspace_id=workspace_id,
        session_id=session_id,
        turn_id=resolved_turn_id,
        artifact_type=primary_artifact.artifact_type,
        schema_id=primary_artifact.schema_id,
        schema_version="v1",
        data=validated_dict,
        content_sha256=compute_sha256(validated_dict),
        status=AiArtifactStatus.VALIDATED,
    )

    emitted_events.append(
        store.append_event(
            session_id,
            workspace_id=workspace_id,
            turn_id=resolved_turn_id,
            event_type=AiEventType.ARTIFACT_EMITTED,
            payload={
                "artifact_id": str(artifact_record.id),
                "artifact_type": artifact_record.artifact_type,
                "schema_id": artifact_record.schema_id,
                "content_sha256": artifact_record.content_sha256,
                "citation_count": len(worker_result.citations),
            },
            source=AiEventSource.WORKFLOW,
        )
    )

    est_cost = (
        worker_result.usage.estimated_cost
        if worker_result.usage.estimated_cost is not None
        else Decimal("0")
    )
    emitted_events.append(
        store.append_event(
            session_id,
            workspace_id=workspace_id,
            turn_id=resolved_turn_id,
            event_type=AiEventType.USAGE_RECORDED,
            payload={
                "provider": worker_result.usage.provider,
                "model": worker_result.usage.model,
                "input_units": worker_result.usage.input_units,
                "output_units": worker_result.usage.output_units,
                "estimated_cost_usd": str(est_cost),
                "skill_id": route.skill_id,
                "skill_version": route.skill_version,
            },
            source=AiEventSource.PROVIDER,
        )
    )

    done_cp = checkpoints.create_checkpoint(
        session_id=session_id,
        workspace_id=workspace_id,
        turn_id=resolved_turn_id,
        sequence=store.get_last_sequence(session_id, workspace_id=workspace_id),
        checkpoint_type=AiCheckpointType.TURN_COMPLETE,
        state=CheckpointState(
            current_plan=[f"specialist:{route.task_type.value}"],
            completed_steps=[f"specialist:{route.task_type.value}"],
            artifact_refs=[artifact_record.id],
            metadata={"schema_id": artifact_record.schema_id},
        ),
    )
    emitted_events.append(
        store.append_event(
            session_id,
            workspace_id=workspace_id,
            turn_id=resolved_turn_id,
            event_type=AiEventType.CHECKPOINT_CREATED,
            payload={
                "checkpoint_id": str(done_cp.id),
                "checkpoint_type": AiCheckpointType.TURN_COMPLETE.value,
                "state_sha256": done_cp.state_sha256,
            },
            source=AiEventSource.WORKFLOW,
        )
    )
    emitted_events.append(
        store.append_event(
            session_id,
            workspace_id=workspace_id,
            turn_id=resolved_turn_id,
            event_type=AiEventType.TURN_COMPLETED,
            payload={
                "specialist": route.worker_name,
                "task_type": route.task_type.value,
                "artifact_id": str(artifact_record.id),
            },
            source=AiEventSource.WORKFLOW,
        )
    )

    sink.record_span(
        TraceSpan(
            name=f"ai_runtime.specialist.{route.task_type.value}",
            tenant_id=workspace_id,
            workspace_id=workspace_id,
            session_id=session_id,
            turn_id=resolved_turn_id,
            provider=worker_result.usage.provider,
            model=worker_result.usage.model,
            skill_id=route.skill_id,
            skill_version=route.skill_version,
            status="ok",
            ended_at=datetime.now(UTC),
            latency_ms=latency_ms,
            attributes={
                "schema_id": artifact_record.schema_id,
                "content_sha256": artifact_record.content_sha256,
            },
        )
    )

    return SpecialistRunResult(
        task_type=route.task_type,
        session_id=session_id,
        turn_id=resolved_turn_id,
        worker_result=worker_result,
        artifact_record=artifact_record,
        events=emitted_events,
        latency_ms=latency_ms,
        prompt_version=prompt_version,
        skill_id=route.skill_id,
        skill_version=route.skill_version,
    )


def run_dual_run_parity_check(
    *,
    task_type: WorkerTaskType | str,
    workspace_id: UUID,
    actor_user_id: UUID,
    topic: str,
    brand_context: dict[str, Any],
    client_id: UUID | None = None,
    constraints: dict[str, Any] | None = None,
    muse_adapter: MuseAdapter | None = None,
    skill_registry: SkillRegistry | None = None,
) -> ParityReport:
    """Compare legacy synchronous specialist output vs durable child-workflow output."""
    route = route_task(task_type)
    adapter: MuseAdapter = muse_adapter or MockMuseAdapter()
    registry: SkillRegistry = skill_registry or SkillRegistry()
    shared_turn_id = uuid4()

    legacy_envelope = WorkerJobEnvelope(
        job_id=shared_turn_id,
        workspace_id=workspace_id,
        client_id=client_id,
        actor_user_id=actor_user_id,
        task_type=route.task_type,
        skill_id=route.skill_id,
        skill_version=route.skill_version,
        constraints=dict(constraints or {}),
        requested_output_schema=route.requested_output_schema,
    )
    legacy_result, legacy_model, _lat, _pv = _run_legacy_specialist(
        task_type=route.task_type,
        envelope=legacy_envelope,
        topic=topic,
        brand_context=brand_context,
        skill_registry=registry,
        muse_adapter=adapter,
    )
    legacy_dict = legacy_model.model_dump(mode="json")
    legacy_sha256 = compute_sha256(legacy_dict)
    legacy_schema_id = legacy_result.artifacts[0].schema_id

    durable_run = execute_specialist_durable(
        task_type=route.task_type,
        workspace_id=workspace_id,
        session_id=uuid4(),
        actor_user_id=actor_user_id,
        topic=topic,
        brand_context=brand_context,
        client_id=client_id,
        constraints=constraints,
        turn_id=shared_turn_id,
        muse_adapter=adapter,
        skill_registry=registry,
    )
    durable_sha256 = durable_run.artifact_record.content_sha256
    durable_schema_id = durable_run.artifact_record.schema_id

    differences: list[str] = []
    if legacy_schema_id != durable_schema_id:
        differences.append(
            f"schema_id mismatch: legacy={legacy_schema_id}, durable={durable_schema_id}"
        )
    if legacy_sha256 != durable_sha256:
        differences.append(
            f"content_sha256 mismatch: legacy={legacy_sha256}, durable={durable_sha256}"
        )
    if len(legacy_result.citations) != len(durable_run.worker_result.citations):
        differences.append(
            f"citation count mismatch: legacy={len(legacy_result.citations)}, "
            f"durable={len(durable_run.worker_result.citations)}"
        )
    if legacy_result.usage.provider != durable_run.worker_result.usage.provider:
        differences.append("usage.provider mismatch")
    if legacy_result.usage.model != durable_run.worker_result.usage.model:
        differences.append("usage.model mismatch")

    return ParityReport(
        task_type=route.task_type,
        is_equivalent=len(differences) == 0,
        legacy_schema_id=legacy_schema_id,
        durable_schema_id=durable_schema_id,
        legacy_content_sha256=legacy_sha256,
        durable_content_sha256=durable_sha256,
        differences=differences,
        legacy_usage=legacy_result.usage.model_dump(mode="json"),
        durable_usage=durable_run.worker_result.usage.model_dump(mode="json"),
    )


def run_parent_campaign_workflow(
    *,
    parent_session_id: UUID,
    workspace_id: UUID,
    actor_user_id: UUID,
    topic: str,
    brand_context: dict[str, Any],
    client_id: UUID | None = None,
    event_store: EventStore | None = None,
    checkpoint_manager: CheckpointManager | None = None,
    approval_service: ApprovalService | None = None,
    observability_sink: ObservabilitySink | None = None,
    muse_adapter: MuseAdapter | None = None,
    skill_registry: SkillRegistry | None = None,
) -> CampaignWorkflowResult:
    """Orchestrate research -> strategy (writing + seo_aeo) -> creative (media_plan) -> review."""
    store: EventStore = event_store or InMemoryEventStore()
    checkpoints: CheckpointManager = checkpoint_manager or CheckpointManager()
    approvals: ApprovalService = approval_service or ApprovalService()
    sink: ObservabilitySink = observability_sink or InMemoryObservabilitySink()
    adapter: MuseAdapter = muse_adapter or MockMuseAdapter()
    registry: SkillRegistry = skill_registry or SkillRegistry()

    store.append_event(
        parent_session_id,
        workspace_id=workspace_id,
        event_type=AiEventType.SESSION_CREATED,
        payload={"workflow": "parent_campaign", "topic": topic},
        source=AiEventSource.WORKFLOW,
    )

    # Step 1: Research
    research_res = execute_specialist_durable(
        task_type=WorkerTaskType.RESEARCH,
        workspace_id=workspace_id,
        session_id=parent_session_id,
        actor_user_id=actor_user_id,
        topic=topic,
        brand_context=brand_context,
        client_id=client_id,
        event_store=store,
        checkpoint_manager=checkpoints,
        observability_sink=sink,
        muse_adapter=adapter,
        skill_registry=registry,
    )

    # Step 2: Strategy (Writing + SEO/AEO linked to Research artifact)
    strategy_constraints = {
        "upstream_research_artifact_id": str(research_res.artifact_record.id),
        "upstream_research_sha256": research_res.artifact_record.content_sha256,
    }
    writing_res = execute_specialist_durable(
        task_type=WorkerTaskType.WRITING,
        workspace_id=workspace_id,
        session_id=parent_session_id,
        actor_user_id=actor_user_id,
        topic=topic,
        brand_context=brand_context,
        client_id=client_id,
        constraints=strategy_constraints,
        event_store=store,
        checkpoint_manager=checkpoints,
        observability_sink=sink,
        muse_adapter=adapter,
        skill_registry=registry,
    )
    seo_res = execute_specialist_durable(
        task_type=WorkerTaskType.SEO_AEO,
        workspace_id=workspace_id,
        session_id=parent_session_id,
        actor_user_id=actor_user_id,
        topic=topic,
        brand_context=brand_context,
        client_id=client_id,
        constraints=strategy_constraints,
        event_store=store,
        checkpoint_manager=checkpoints,
        observability_sink=sink,
        muse_adapter=adapter,
        skill_registry=registry,
    )

    # Step 3: Creative (Media Plan linked to Strategy artifacts)
    creative_constraints = {
        "upstream_writing_artifact_id": str(writing_res.artifact_record.id),
        "upstream_seo_aeo_artifact_id": str(seo_res.artifact_record.id),
    }
    media_res = execute_specialist_durable(
        task_type=WorkerTaskType.MEDIA_PLAN,
        workspace_id=workspace_id,
        session_id=parent_session_id,
        actor_user_id=actor_user_id,
        topic=topic,
        brand_context=brand_context,
        client_id=client_id,
        constraints=creative_constraints,
        event_store=store,
        checkpoint_manager=checkpoints,
        observability_sink=sink,
        muse_adapter=adapter,
        skill_registry=registry,
    )

    # Step 4: Review gate bound to exact SHA-256 over all produced campaign artifacts
    review_turn_id = uuid4()
    review_tool_call_id = uuid4()
    artifact_bundle_hashes = {
        "research": research_res.artifact_record.content_sha256,
        "writing": writing_res.artifact_record.content_sha256,
        "seo_aeo": seo_res.artifact_record.content_sha256,
        "media_plan": media_res.artifact_record.content_sha256,
    }
    campaign_subject_sha256 = compute_sha256(
        {
            "parent_session_id": str(parent_session_id),
            "workspace_id": str(workspace_id),
            "topic": topic,
            "artifacts": artifact_bundle_hashes,
        }
    )

    review_approval = approvals.request_approval(
        workspace_id=workspace_id,
        session_id=parent_session_id,
        turn_id=review_turn_id,
        tool_call_id=review_tool_call_id,
        approval_type=AiApprovalType.PUBLISH,
        subject_sha256=campaign_subject_sha256,
        requested_by_user_id=actor_user_id,
        required_permission="ai:approve",
        scope={
            "stage": "campaign_review",
            "topic": topic,
            "artifact_ids": [
                str(research_res.artifact_record.id),
                str(writing_res.artifact_record.id),
                str(seo_res.artifact_record.id),
                str(media_res.artifact_record.id),
            ],
        },
    )

    review_cp = checkpoints.create_checkpoint(
        session_id=parent_session_id,
        workspace_id=workspace_id,
        turn_id=review_turn_id,
        sequence=store.get_last_sequence(parent_session_id, workspace_id=workspace_id),
        checkpoint_type=AiCheckpointType.APPROVAL_WAIT,
        state=CheckpointState(
            current_plan=["research", "writing", "seo_aeo", "media_plan", "review"],
            completed_steps=["research", "writing", "seo_aeo", "media_plan"],
            pending_approval_ids=[review_approval.id],
            artifact_refs=[
                research_res.artifact_record.id,
                writing_res.artifact_record.id,
                seo_res.artifact_record.id,
                media_res.artifact_record.id,
            ],
        ),
    )
    store.append_event(
        parent_session_id,
        workspace_id=workspace_id,
        turn_id=review_turn_id,
        event_type=AiEventType.CHECKPOINT_CREATED,
        payload={
            "checkpoint_id": str(review_cp.id),
            "checkpoint_type": AiCheckpointType.APPROVAL_WAIT.value,
            "state_sha256": review_cp.state_sha256,
        },
        source=AiEventSource.WORKFLOW,
    )
    store.append_event(
        parent_session_id,
        workspace_id=workspace_id,
        turn_id=review_turn_id,
        event_type=AiEventType.APPROVAL_REQUESTED,
        payload={
            "approval_id": str(review_approval.id),
            "stage": "campaign_review",
            "subject_sha256": review_approval.subject_sha256,
        },
        source=AiEventSource.APPROVAL,
    )

    all_events = store.list_events(
        parent_session_id, workspace_id=workspace_id, after_sequence=0, limit=10_000
    )
    projection = rebuild_session_projection(parent_session_id, workspace_id, all_events)

    return CampaignWorkflowResult(
        parent_session_id=parent_session_id,
        workspace_id=workspace_id,
        research=research_res,
        writing=writing_res,
        seo_aeo=seo_res,
        media_plan=media_res,
        review_approval=review_approval,
        projection=projection,
    )
