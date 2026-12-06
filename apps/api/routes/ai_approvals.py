"""Tenant-scoped Durable AI approval resolution and tool-call cancellation endpoints."""

from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends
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
from packages.ai_runtime import AiToolCallRecord, ApprovalResolveOut
from packages.tenancy import tenant_transaction

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}/ai", tags=["ai-approvals"])


class ResolveAiApprovalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approved", "rejected"]
    review_notes: str | None = Field(default=None, max_length=2000)
    expected_subject_sha256: str | None = Field(default=None, min_length=64, max_length=64)


class CancelToolCallRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(default="cancelled_by_operator", max_length=300)


@router.post("/approvals/{approval_id}/resolve", response_model=ApprovalResolveOut)
def post_resolve_ai_approval(
    workspace_id: UUID,
    approval_id: UUID,
    body: ResolveAiApprovalRequest,
    actor: Annotated[AuthenticatedActor, Depends(get_current_actor)],
    session_factory: Annotated[sessionmaker[Session], Depends(get_session_factory)],
    container: Annotated[AppContainer, Depends(get_container)],
    request_id: Annotated[UUID, Depends(get_request_id)],
) -> ApprovalResolveOut:
    with tenant_transaction(
        session_factory,
        user_id=actor.user_id,
        workspace_id=workspace_id,
        request_id=request_id,
    ) as (_session, ctx):
        return container.ai_runtime_service.resolve_approval(
            ctx,
            approval_id=approval_id,
            decision=body.decision,
            review_notes=body.review_notes,
            expected_subject_sha256=body.expected_subject_sha256,
        )


@router.post("/tool-calls/{tool_call_id}/cancel", response_model=AiToolCallRecord)
def post_cancel_ai_tool_call(
    workspace_id: UUID,
    tool_call_id: UUID,
    actor: Annotated[AuthenticatedActor, Depends(get_current_actor)],
    session_factory: Annotated[sessionmaker[Session], Depends(get_session_factory)],
    container: Annotated[AppContainer, Depends(get_container)],
    request_id: Annotated[UUID, Depends(get_request_id)],
    body: CancelToolCallRequest | None = None,
) -> AiToolCallRecord:
    with tenant_transaction(
        session_factory,
        user_id=actor.user_id,
        workspace_id=workspace_id,
        request_id=request_id,
    ) as (_session, ctx):
        return container.ai_runtime_service.cancel_tool_call(
            ctx,
            tool_call_id=tool_call_id,
            reason=body.reason if body else "cancelled_by_operator",
        )
