"""Tenant-scoped Durable AI event replay and SSE streaming endpoints."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session, sessionmaker

from apps.api.deps import (
    AppContainer,
    AuthenticatedActor,
    get_container,
    get_current_actor,
    get_request_id,
    get_session_factory,
)
from packages.ai_runtime import EventReplayOut, format_sse_event
from packages.shared.enums import AiVisibility
from packages.tenancy import tenant_transaction

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}/ai", tags=["ai-events"])


@router.get("/sessions/{session_id}/events", response_model=EventReplayOut)
def get_ai_session_events(
    workspace_id: UUID,
    session_id: UUID,
    actor: Annotated[AuthenticatedActor, Depends(get_current_actor)],
    session_factory: Annotated[sessionmaker[Session], Depends(get_session_factory)],
    container: Annotated[AppContainer, Depends(get_container)],
    request_id: Annotated[UUID, Depends(get_request_id)],
    after: Annotated[int, Query(ge=0)] = 0,
    visibility: Annotated[AiVisibility | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 500,
) -> EventReplayOut:
    with tenant_transaction(
        session_factory,
        user_id=actor.user_id,
        workspace_id=workspace_id,
        request_id=request_id,
    ) as (_session, ctx):
        return container.ai_runtime_service.replay_events(
            ctx,
            session_id=session_id,
            after_sequence=after,
            visibility=visibility,
            limit=limit,
        )


@router.get("/sessions/{session_id}/events/stream")
def stream_ai_session_events(
    workspace_id: UUID,
    session_id: UUID,
    actor: Annotated[AuthenticatedActor, Depends(get_current_actor)],
    session_factory: Annotated[sessionmaker[Session], Depends(get_session_factory)],
    container: Annotated[AppContainer, Depends(get_container)],
    request_id: Annotated[UUID, Depends(get_request_id)],
    after: Annotated[int, Query(ge=0)] = 0,
    visibility: Annotated[AiVisibility | None, Query()] = None,
) -> StreamingResponse:
    """Stream persisted sequence-ordered events as Server-Sent Events (persist-before-publish)."""
    with tenant_transaction(
        session_factory,
        user_id=actor.user_id,
        workspace_id=workspace_id,
        request_id=request_id,
    ) as (_session, ctx):
        replay = container.ai_runtime_service.replay_events(
            ctx,
            session_id=session_id,
            after_sequence=after,
            visibility=visibility,
            limit=1000,
        )

    def _event_generator() -> Iterator[str]:
        yield ": connected\n\n"
        for event in replay.events:
            yield format_sse_event(event)
        yield f": cursor={replay.last_sequence}\n\n"

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
