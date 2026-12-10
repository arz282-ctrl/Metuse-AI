"""Authenticated Vercel Workflows -> FastAPI default system-of-record step callback endpoints."""

from __future__ import annotations

import hmac
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, status
from pydantic import BaseModel, ConfigDict, Field

from apps.api.deps import AppContainer, get_container
from packages.ai_runtime.contracts import BlobRef
from packages.shared.enums import (
    AiEventSource,
    AiEventType,
    AiToolScope,
    AiVisibility,
)
from packages.shared.errors import (
    AuthenticationError,
    BadRequestError,
    WorkspaceAccessDeniedError,
)

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}/ai", tags=["ai-workflows"])


def verify_workflow_service_token(
    workspace_id: UUID,
    container: Annotated[AppContainer, Depends(get_container)],
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
    header_workspace_id: Annotated[str | None, Header(alias="X-Metuse-Workspace-Id")] = None,
) -> None:
    """Authenticate machine-to-machine Vercel Workflow callbacks via constant-time token compare."""
    expected = container.settings.vercel_workflow_token.get_secret_value().strip()
    if not expected:
        raise AuthenticationError("Vercel workflow service token is not configured")
    if not authorization or not authorization.startswith("Bearer "):
        raise AuthenticationError("Missing Bearer workflow service token")
    provided = authorization[len("Bearer ") :].strip()
    if not provided or not hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8")):
        raise AuthenticationError("Invalid workflow service token")

    if header_workspace_id is not None and header_workspace_id.strip():
        try:
            parsed_ws = UUID(header_workspace_id.strip())
        except ValueError as exc:
            raise BadRequestError("Malformed X-Metuse-Workspace-Id correlation header") from exc
        if parsed_ws != workspace_id:
            raise WorkspaceAccessDeniedError(
                "X-Metuse-Workspace-Id does not match target workspace route"
            )


class WorkflowPersistEventRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    turn_id: UUID | None = None
    event_type: AiEventType
    source: AiEventSource = AiEventSource.WORKFLOW
    visibility: AiVisibility = AiVisibility.USER
    payload: dict[str, Any] = Field(default_factory=dict)
    payload_blob_ref: str | None = None
    payload_sha256: str | None = None


class WorkflowStageTurnInputRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_message: str = Field(min_length=1, max_length=64_000)
    tool_requests: list[dict[str, Any]] = Field(default_factory=list)
    constraints: dict[str, Any] = Field(default_factory=dict)


class WorkflowProviderCallRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: UUID
    turn_id: UUID
    capability: str = Field(min_length=1, max_length=120)
    output_schema_id: str = Field(min_length=1, max_length=160)
    prompt_version: str = Field(default="1.0.0", min_length=1, max_length=64)
    prompt_blob_ref: BlobRef
    request_sha256: str = Field(min_length=64, max_length=64)
    primary_provider: str = Field(default="meta_muse", min_length=1, max_length=64)
    primary_model: str | None = None
    is_approved_external_action: bool = False
    workflow_run_id: str | None = None
    deployment_id: str | None = None
    attempt_number: int = Field(default=1, ge=1, le=20)


class WorkflowExecuteToolRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: UUID
    turn_id: UUID
    tool_call_id: UUID
    tool_name: str = Field(min_length=1, max_length=120)
    tool_version: str = Field(default="1.0.0", min_length=1, max_length=32)
    requested_scope: list[AiToolScope] = Field(default_factory=list)
    input_blob_ref: BlobRef
    input_sha256: str = Field(min_length=64, max_length=64)
    approval_id: UUID | None = None
    approved_subject_sha256: str | None = Field(default=None, min_length=64, max_length=64)
    workflow_run_id: str | None = None
    deployment_id: str | None = None


@router.post(
    "/sessions/{session_id}/events",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(verify_workflow_service_token)],
)
def post_workflow_persist_event(
    workspace_id: UUID,
    session_id: UUID,
    body: WorkflowPersistEventRequest,
    container: Annotated[AppContainer, Depends(get_container)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, Any]:
    event = container.ai_runtime_service.workflow_persist_event(
        workspace_id=workspace_id,
        session_id=session_id,
        turn_id=body.turn_id,
        event_type=body.event_type,
        source=body.source,
        visibility=body.visibility,
        payload=body.payload,
        payload_blob_ref=body.payload_blob_ref,
        idempotency_key=idempotency_key or "",
    )
    return {
        "event_id": str(event.id),
        "id": str(event.id),
        "sequence": event.sequence,
        "created_at": event.created_at.isoformat(),
    }


@router.post(
    "/sessions/{session_id}/turns/{turn_id}/stage-input",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(verify_workflow_service_token)],
)
def post_workflow_stage_turn_input(
    workspace_id: UUID,
    session_id: UUID,
    turn_id: UUID,
    body: WorkflowStageTurnInputRequest,
    container: Annotated[AppContainer, Depends(get_container)],
) -> dict[str, Any]:
    return container.ai_runtime_service.workflow_stage_turn_input(
        workspace_id=workspace_id,
        session_id=session_id,
        turn_id=turn_id,
        user_message=body.user_message,
        tool_requests=body.tool_requests,
        constraints=body.constraints,
    )


@router.post(
    "/sessions/{session_id}/turns/{turn_id}/provider-call",
    dependencies=[Depends(verify_workflow_service_token)],
)
def post_workflow_provider_call(
    workspace_id: UUID,
    session_id: UUID,
    turn_id: UUID,
    body: WorkflowProviderCallRequest,
    container: Annotated[AppContainer, Depends(get_container)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, Any]:
    if body.session_id != session_id or body.turn_id != turn_id:
        raise BadRequestError("Provider call route identifiers do not match request envelope")
    return container.ai_runtime_service.workflow_provider_call(
        workspace_id=workspace_id,
        session_id=session_id,
        turn_id=turn_id,
        capability=body.capability,
        output_schema_id=body.output_schema_id,
        prompt_version=body.prompt_version,
        prompt_blob_ref=body.prompt_blob_ref,
        request_sha256=body.request_sha256,
        idempotency_key=idempotency_key or "",
        primary_provider=body.primary_provider,
        primary_model=body.primary_model,
        is_approved_external_action=body.is_approved_external_action,
        workflow_run_id=body.workflow_run_id,
    )


@router.post(
    "/tool-calls/{tool_call_id}/execute",
    dependencies=[Depends(verify_workflow_service_token)],
)
def post_workflow_execute_tool(
    workspace_id: UUID,
    tool_call_id: UUID,
    body: WorkflowExecuteToolRequest,
    container: Annotated[AppContainer, Depends(get_container)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, Any]:
    if body.tool_call_id != tool_call_id:
        raise BadRequestError("Tool call route identifier does not match request envelope")
    return container.ai_runtime_service.workflow_execute_tool(
        workspace_id=workspace_id,
        session_id=body.session_id,
        turn_id=body.turn_id,
        tool_call_id=tool_call_id,
        tool_name=body.tool_name,
        tool_version=body.tool_version,
        requested_scope=body.requested_scope,
        input_blob_ref=body.input_blob_ref,
        input_sha256=body.input_sha256,
        idempotency_key=idempotency_key or "",
        approval_id=body.approval_id,
        approved_subject_sha256=body.approved_subject_sha256,
    )
