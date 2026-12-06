"""Tenant-scoped Durable AI Runtime session, turn, checkpoint, context, and operator endpoints."""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session, sessionmaker

from apps.api.deps import (
    AppContainer,
    AuthenticatedActor,
    get_container,
    get_current_actor,
    get_request_id,
    get_session_factory,
)
from packages.ai_runtime import (
    AiCheckpointRecord,
    AiSessionRecord,
    CompactSessionOut,
    ContextReading,
    OperatorHealthOut,
    ResumeSessionOut,
    SessionDetailOut,
    TurnSubmitOut,
)
from packages.shared.enums import WorkerTaskType
from packages.storage.protocol import PresignedDownloadUrl
from packages.tenancy import tenant_transaction

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}/ai", tags=["ai-runtime"])


class CreateAiSessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client_id: UUID | None = None
    project_id: UUID | None = None
    title: str | None = Field(default=None, max_length=240)
    persona_id: str | None = Field(default=None, max_length=64)
    metadata: dict[str, Any] = Field(default_factory=dict)


class SubmitAiTurnRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=32_000)
    task_type: WorkerTaskType | None = None
    tool_request: dict[str, Any] | None = None
    constraints: dict[str, Any] = Field(default_factory=dict)


class InterruptSessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(default="interrupted_by_user", max_length=300)


class ResumeSessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    turn_id: UUID | None = None


class BlobDownloadUrlRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    blob_key: str = Field(min_length=1, max_length=1024)
    download_filename: str | None = Field(default=None, max_length=120)


class PresignedDownloadOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str
    bucket: str
    key: str
    expires_in: int


@router.get("/health", response_model=OperatorHealthOut)
def get_ai_runtime_health(
    workspace_id: UUID,
    actor: Annotated[AuthenticatedActor, Depends(get_current_actor)],
    session_factory: Annotated[sessionmaker[Session], Depends(get_session_factory)],
    container: Annotated[AppContainer, Depends(get_container)],
    request_id: Annotated[UUID, Depends(get_request_id)],
) -> OperatorHealthOut:
    with tenant_transaction(
        session_factory,
        user_id=actor.user_id,
        workspace_id=workspace_id,
        request_id=request_id,
    ) as (_session, ctx):
        return container.ai_runtime_service.get_operator_health(ctx)


@router.post("/sessions", response_model=AiSessionRecord, status_code=status.HTTP_201_CREATED)
def post_create_ai_session(
    workspace_id: UUID,
    body: CreateAiSessionRequest,
    actor: Annotated[AuthenticatedActor, Depends(get_current_actor)],
    session_factory: Annotated[sessionmaker[Session], Depends(get_session_factory)],
    container: Annotated[AppContainer, Depends(get_container)],
    request_id: Annotated[UUID, Depends(get_request_id)],
) -> AiSessionRecord:
    with tenant_transaction(
        session_factory,
        user_id=actor.user_id,
        workspace_id=workspace_id,
        request_id=request_id,
    ) as (_session, ctx):
        return container.ai_runtime_service.create_session(
            ctx,
            client_id=body.client_id,
            project_id=body.project_id,
            title=body.title,
            persona_id=body.persona_id,
            metadata=body.metadata,
        )


@router.get("/sessions", response_model=list[AiSessionRecord])
def get_list_ai_sessions(
    workspace_id: UUID,
    actor: Annotated[AuthenticatedActor, Depends(get_current_actor)],
    session_factory: Annotated[sessionmaker[Session], Depends(get_session_factory)],
    container: Annotated[AppContainer, Depends(get_container)],
    request_id: Annotated[UUID, Depends(get_request_id)],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[AiSessionRecord]:
    with tenant_transaction(
        session_factory,
        user_id=actor.user_id,
        workspace_id=workspace_id,
        request_id=request_id,
    ) as (_session, ctx):
        return container.ai_runtime_service.list_sessions(ctx, limit=limit)


@router.get("/sessions/{session_id}", response_model=SessionDetailOut)
def get_ai_session_detail(
    workspace_id: UUID,
    session_id: UUID,
    actor: Annotated[AuthenticatedActor, Depends(get_current_actor)],
    session_factory: Annotated[sessionmaker[Session], Depends(get_session_factory)],
    container: Annotated[AppContainer, Depends(get_container)],
    request_id: Annotated[UUID, Depends(get_request_id)],
) -> SessionDetailOut:
    with tenant_transaction(
        session_factory,
        user_id=actor.user_id,
        workspace_id=workspace_id,
        request_id=request_id,
    ) as (_session, ctx):
        return container.ai_runtime_service.get_session_detail(ctx, session_id=session_id)


@router.delete("/sessions/{session_id}")
def delete_ai_session(
    workspace_id: UUID,
    session_id: UUID,
    actor: Annotated[AuthenticatedActor, Depends(get_current_actor)],
    session_factory: Annotated[sessionmaker[Session], Depends(get_session_factory)],
    container: Annotated[AppContainer, Depends(get_container)],
    request_id: Annotated[UUID, Depends(get_request_id)],
) -> dict[str, Any]:
    with tenant_transaction(
        session_factory,
        user_id=actor.user_id,
        workspace_id=workspace_id,
        request_id=request_id,
    ) as (_session, ctx):
        return container.ai_runtime_service.delete_session(ctx, session_id=session_id)


@router.post(
    "/sessions/{session_id}/turns",
    response_model=TurnSubmitOut,
    status_code=status.HTTP_201_CREATED,
)
def post_ai_turn(
    workspace_id: UUID,
    session_id: UUID,
    body: SubmitAiTurnRequest,
    actor: Annotated[AuthenticatedActor, Depends(get_current_actor)],
    session_factory: Annotated[sessionmaker[Session], Depends(get_session_factory)],
    container: Annotated[AppContainer, Depends(get_container)],
    request_id: Annotated[UUID, Depends(get_request_id)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> TurnSubmitOut:
    with tenant_transaction(
        session_factory,
        user_id=actor.user_id,
        workspace_id=workspace_id,
        request_id=request_id,
    ) as (_session, ctx):
        return container.ai_runtime_service.submit_turn(
            ctx,
            session_id=session_id,
            message=body.message,
            idempotency_key=idempotency_key,
            task_type=body.task_type,
            tool_request=body.tool_request,
            constraints=body.constraints,
        )


@router.post("/sessions/{session_id}/interrupt", response_model=AiSessionRecord)
def post_interrupt_ai_session(
    workspace_id: UUID,
    session_id: UUID,
    actor: Annotated[AuthenticatedActor, Depends(get_current_actor)],
    session_factory: Annotated[sessionmaker[Session], Depends(get_session_factory)],
    container: Annotated[AppContainer, Depends(get_container)],
    request_id: Annotated[UUID, Depends(get_request_id)],
    body: InterruptSessionRequest | None = None,
) -> AiSessionRecord:
    with tenant_transaction(
        session_factory,
        user_id=actor.user_id,
        workspace_id=workspace_id,
        request_id=request_id,
    ) as (_session, ctx):
        return container.ai_runtime_service.interrupt_session(
            ctx,
            session_id=session_id,
            reason=body.reason if body else "interrupted_by_user",
        )


@router.post("/sessions/{session_id}/resume", response_model=ResumeSessionOut)
def post_resume_ai_session(
    workspace_id: UUID,
    session_id: UUID,
    actor: Annotated[AuthenticatedActor, Depends(get_current_actor)],
    session_factory: Annotated[sessionmaker[Session], Depends(get_session_factory)],
    container: Annotated[AppContainer, Depends(get_container)],
    request_id: Annotated[UUID, Depends(get_request_id)],
    body: ResumeSessionRequest | None = None,
) -> ResumeSessionOut:
    with tenant_transaction(
        session_factory,
        user_id=actor.user_id,
        workspace_id=workspace_id,
        request_id=request_id,
    ) as (_session, ctx):
        return container.ai_runtime_service.resume_session(
            ctx,
            session_id=session_id,
            turn_id=body.turn_id if body else None,
        )


@router.post("/sessions/{session_id}/compact", response_model=CompactSessionOut)
def post_compact_ai_session(
    workspace_id: UUID,
    session_id: UUID,
    actor: Annotated[AuthenticatedActor, Depends(get_current_actor)],
    session_factory: Annotated[sessionmaker[Session], Depends(get_session_factory)],
    container: Annotated[AppContainer, Depends(get_container)],
    request_id: Annotated[UUID, Depends(get_request_id)],
) -> CompactSessionOut:
    with tenant_transaction(
        session_factory,
        user_id=actor.user_id,
        workspace_id=workspace_id,
        request_id=request_id,
    ) as (_session, ctx):
        return container.ai_runtime_service.compact_session(ctx, session_id=session_id)


@router.get("/sessions/{session_id}/checkpoints", response_model=list[AiCheckpointRecord])
def get_ai_session_checkpoints(
    workspace_id: UUID,
    session_id: UUID,
    actor: Annotated[AuthenticatedActor, Depends(get_current_actor)],
    session_factory: Annotated[sessionmaker[Session], Depends(get_session_factory)],
    container: Annotated[AppContainer, Depends(get_container)],
    request_id: Annotated[UUID, Depends(get_request_id)],
) -> list[AiCheckpointRecord]:
    with tenant_transaction(
        session_factory,
        user_id=actor.user_id,
        workspace_id=workspace_id,
        request_id=request_id,
    ) as (_session, ctx):
        return container.ai_runtime_service.list_checkpoints(ctx, session_id=session_id)


@router.get("/sessions/{session_id}/context", response_model=ContextReading)
def get_ai_session_context(
    workspace_id: UUID,
    session_id: UUID,
    actor: Annotated[AuthenticatedActor, Depends(get_current_actor)],
    session_factory: Annotated[sessionmaker[Session], Depends(get_session_factory)],
    container: Annotated[AppContainer, Depends(get_container)],
    request_id: Annotated[UUID, Depends(get_request_id)],
) -> ContextReading:
    with tenant_transaction(
        session_factory,
        user_id=actor.user_id,
        workspace_id=workspace_id,
        request_id=request_id,
    ) as (_session, ctx):
        return container.ai_runtime_service.get_context(ctx, session_id=session_id)


@router.post("/sessions/{session_id}/blobs/download-url", response_model=PresignedDownloadOut)
def post_ai_blob_download_url(
    workspace_id: UUID,
    session_id: UUID,
    body: BlobDownloadUrlRequest,
    actor: Annotated[AuthenticatedActor, Depends(get_current_actor)],
    session_factory: Annotated[sessionmaker[Session], Depends(get_session_factory)],
    container: Annotated[AppContainer, Depends(get_container)],
    request_id: Annotated[UUID, Depends(get_request_id)],
) -> PresignedDownloadOut:
    with tenant_transaction(
        session_factory,
        user_id=actor.user_id,
        workspace_id=workspace_id,
        request_id=request_id,
    ) as (_session, ctx):
        signed: PresignedDownloadUrl = container.ai_runtime_service.create_blob_download_url(
            ctx,
            session_id=session_id,
            blob_key=body.blob_key,
            download_filename=body.download_filename,
        )
        return PresignedDownloadOut(
            url=signed.url,
            bucket=signed.bucket,
            key=signed.key,
            expires_in=signed.expires_in,
        )
