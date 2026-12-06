"""Append-only durable AI event store, deterministic projection replay, and SSE formatting."""

from __future__ import annotations

import threading
from collections.abc import Iterable, Sequence
from decimal import Decimal
from typing import Any, Protocol, runtime_checkable
from uuid import UUID, uuid4

from packages.ai_runtime.contracts import (
    EVENT_SCHEMA_VERSION,
    AiEventRecord,
    SessionProjection,
    compute_sha256,
)
from packages.shared.enums import (
    AiEventSource,
    AiEventType,
    AiSessionStatus,
    AiVisibility,
)
from packages.shared.errors import WorkspaceAccessDeniedError
from packages.shared.scrubbing import scrub_secrets

_HIDDEN_COT_EVENT_KEYS = frozenset(
    {
        "hidden_cot",
        "chain_of_thought",
        "internal_reasoning",
        "reasoning_trace",
        "scratchpad",
        "thoughts",
    }
)


def _strip_hidden_cot(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            k: _strip_hidden_cot(v)
            for k, v in value.items()
            if str(k).strip().lower() not in _HIDDEN_COT_EVENT_KEYS
        }
    if isinstance(value, list):
        return [_strip_hidden_cot(item) for item in value]
    return value


def detect_gap(events: Sequence[AiEventRecord], expected_after: int = 0) -> bool:
    """Return True if ordered events have a missing, duplicate, or out-of-order sequence."""
    if not events:
        return False
    expected_next = expected_after + 1
    for event in events:
        if event.sequence != expected_next:
            return True
        expected_next += 1
    return False


@runtime_checkable
class EventStore(Protocol):
    """Append-only event log abstraction implemented by in-memory and DB-backed stores."""

    def append_event(
        self,
        session_id: UUID,
        *,
        workspace_id: UUID,
        event_type: AiEventType,
        payload: dict[str, Any] | None = None,
        turn_id: UUID | None = None,
        visibility: AiVisibility = AiVisibility.USER,
        source: AiEventSource = AiEventSource.WORKFLOW,
        payload_blob_ref: str | None = None,
        event_id: UUID | None = None,
    ) -> AiEventRecord: ...

    def list_events(
        self,
        session_id: UUID,
        *,
        workspace_id: UUID,
        after_sequence: int = 0,
        visibility: AiVisibility | Iterable[AiVisibility] | None = None,
        limit: int = 500,
    ) -> list[AiEventRecord]: ...

    def get_last_sequence(self, session_id: UUID, *, workspace_id: UUID) -> int: ...

    def detect_gap(self, events: Sequence[AiEventRecord], expected_after: int = 0) -> bool: ...


class InMemoryEventStore:
    """Thread-safe per-session append-only event store with strictly monotonic sequences."""

    def __init__(self) -> None:
        self._guard = threading.Lock()
        self._session_locks: dict[UUID, threading.Lock] = {}
        self._session_owners: dict[UUID, UUID] = {}
        self._events: dict[UUID, list[AiEventRecord]] = {}

    def _get_session_lock(self, session_id: UUID) -> threading.Lock:
        with self._guard:
            lock = self._session_locks.get(session_id)
            if lock is None:
                lock = threading.Lock()
                self._session_locks[session_id] = lock
            return lock

    def append_event(
        self,
        session_id: UUID,
        *,
        workspace_id: UUID,
        event_type: AiEventType,
        payload: dict[str, Any] | None = None,
        turn_id: UUID | None = None,
        visibility: AiVisibility = AiVisibility.USER,
        source: AiEventSource = AiEventSource.WORKFLOW,
        payload_blob_ref: str | None = None,
        event_id: UUID | None = None,
    ) -> AiEventRecord:
        """Append a single immutable event using a per-session lock for monotonic sequencing."""
        lock = self._get_session_lock(session_id)
        with lock:
            owner = self._session_owners.get(session_id)
            if owner is not None and owner != workspace_id:
                raise WorkspaceAccessDeniedError(
                    "Session belongs to a different workspace",
                    details={"session_id": str(session_id)},
                )
            self._session_owners[session_id] = workspace_id

            session_events = self._events.setdefault(session_id, [])
            next_sequence = len(session_events) + 1

            raw_payload = payload or {}
            scrubbed = scrub_secrets(raw_payload)
            safe_payload: dict[str, Any] = scrubbed if isinstance(scrubbed, dict) else {}
            if visibility == AiVisibility.USER:
                stripped = _strip_hidden_cot(safe_payload)
                safe_payload = stripped if isinstance(stripped, dict) else {}
            payload_sha256 = compute_sha256(safe_payload)

            record = AiEventRecord(
                session_id=session_id,
                turn_id=turn_id,
                workspace_id=workspace_id,
                sequence=next_sequence,
                event_id=event_id or uuid4(),
                event_type=event_type,
                schema_version=EVENT_SCHEMA_VERSION,
                payload=safe_payload,
                payload_blob_ref=payload_blob_ref,
                payload_sha256=payload_sha256,
                visibility=visibility,
                source=source,
            )
            session_events.append(record)
            return record

    def list_events(
        self,
        session_id: UUID,
        *,
        workspace_id: UUID,
        after_sequence: int = 0,
        visibility: AiVisibility | Iterable[AiVisibility] | None = None,
        limit: int = 500,
    ) -> list[AiEventRecord]:
        """Return events ordered strictly by monotonic sequence (never timestamp)."""
        lock = self._get_session_lock(session_id)
        with lock:
            owner = self._session_owners.get(session_id)
            if owner is None or owner != workspace_id:
                return []

            allowed_vis: set[AiVisibility] | None = None
            if visibility is not None:
                if isinstance(visibility, AiVisibility):
                    allowed_vis = {visibility}
                else:
                    allowed_vis = set(visibility)

            filtered = [
                ev
                for ev in self._events.get(session_id, [])
                if ev.sequence > after_sequence
                and (allowed_vis is None or ev.visibility in allowed_vis)
            ]
            filtered.sort(key=lambda ev: ev.sequence)
            return filtered[: max(0, limit)]

    def get_last_sequence(self, session_id: UUID, *, workspace_id: UUID) -> int:
        """Return the highest committed sequence number for a session (0 if empty)."""
        lock = self._get_session_lock(session_id)
        with lock:
            owner = self._session_owners.get(session_id)
            if owner is None or owner != workspace_id:
                return 0
            events = self._events.get(session_id, [])
            return events[-1].sequence if events else 0

    def detect_gap(self, events: Sequence[AiEventRecord], expected_after: int = 0) -> bool:
        """Detect sequence gaps relative to expected_after."""
        return detect_gap(events, expected_after=expected_after)


def _parse_uuid(value: Any) -> UUID | None:
    if isinstance(value, UUID):
        return value
    if isinstance(value, str) and value.strip():
        try:
            return UUID(value.strip())
        except ValueError:
            return None
    return None


def _parse_decimal(value: Any) -> Decimal:
    if value is None:
        return Decimal("0")
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(value))
    except Exception:
        return Decimal("0")


def rebuild_session_projection(
    session_id: UUID,
    workspace_id: UUID,
    events: Sequence[AiEventRecord],
) -> SessionProjection:
    """Deterministically replay events in sequence order to reconstruct session state."""
    scoped = [
        ev for ev in events if ev.session_id == session_id and ev.workspace_id == workspace_id
    ]
    scoped.sort(key=lambda ev: ev.sequence)

    status = AiSessionStatus.ACTIVE
    last_sequence = 0
    active_turn_id: UUID | None = None
    last_checkpoint_id: UUID | None = None
    seen_turn_ids: set[UUID] = set()
    anonymous_turns = 0
    pending_approvals: list[UUID] = []
    artifact_ids: list[UUID] = []
    total_input_units = 0
    total_output_units = 0
    total_estimated_cost_usd = Decimal("0")

    for ev in scoped:
        last_sequence = ev.sequence
        payload = ev.payload

        if ev.event_type == AiEventType.SESSION_CREATED:
            status = AiSessionStatus.ACTIVE

        elif ev.event_type == AiEventType.TURN_QUEUED:
            if ev.turn_id is not None:
                seen_turn_ids.add(ev.turn_id)
                active_turn_id = ev.turn_id
            else:
                anonymous_turns += 1
            if not pending_approvals:
                status = AiSessionStatus.ACTIVE

        elif ev.event_type == AiEventType.TURN_STARTED:
            if ev.turn_id is not None:
                seen_turn_ids.add(ev.turn_id)
                active_turn_id = ev.turn_id
            status = AiSessionStatus.ACTIVE

        elif ev.event_type == AiEventType.CHECKPOINT_CREATED:
            cp_id = _parse_uuid(payload.get("checkpoint_id"))
            if cp_id is not None:
                last_checkpoint_id = cp_id

        elif ev.event_type == AiEventType.APPROVAL_REQUESTED:
            app_id = _parse_uuid(payload.get("approval_id"))
            if app_id is not None and app_id not in pending_approvals:
                pending_approvals.append(app_id)
            status = AiSessionStatus.WAITING_APPROVAL

        elif ev.event_type == AiEventType.APPROVAL_RESOLVED:
            app_id = _parse_uuid(payload.get("approval_id"))
            if app_id is not None and app_id in pending_approvals:
                pending_approvals.remove(app_id)
            if not pending_approvals and status == AiSessionStatus.WAITING_APPROVAL:
                status = AiSessionStatus.ACTIVE

        elif ev.event_type == AiEventType.ARTIFACT_EMITTED:
            art_id = _parse_uuid(payload.get("artifact_id"))
            if art_id is not None and art_id not in artifact_ids:
                artifact_ids.append(art_id)

        elif ev.event_type == AiEventType.USAGE_RECORDED:
            total_input_units += max(0, int(payload.get("input_units", 0) or 0))
            total_output_units += max(0, int(payload.get("output_units", 0) or 0))
            total_estimated_cost_usd += _parse_decimal(payload.get("estimated_cost_usd"))

        elif ev.event_type == AiEventType.TURN_INTERRUPTED:
            if ev.turn_id is None or active_turn_id == ev.turn_id:
                active_turn_id = None
            status = AiSessionStatus.INTERRUPTED

        elif ev.event_type == AiEventType.TURN_COMPLETED:
            if ev.turn_id is None or active_turn_id == ev.turn_id:
                active_turn_id = None
            if payload.get("session_completed") is True:
                status = AiSessionStatus.COMPLETED
            elif pending_approvals:
                status = AiSessionStatus.WAITING_APPROVAL
            else:
                status = AiSessionStatus.ACTIVE

        elif ev.event_type == AiEventType.TURN_FAILED:
            if ev.turn_id is None or active_turn_id == ev.turn_id:
                active_turn_id = None
            if payload.get("cancelled") is True:
                status = AiSessionStatus.CANCELLED
            else:
                status = AiSessionStatus.FAILED

        elif ev.event_type == AiEventType.SESSION_ARCHIVED:
            active_turn_id = None
            status = AiSessionStatus.ARCHIVED

        elif ev.event_type == AiEventType.SESSION_DELETED:
            active_turn_id = None
            status = AiSessionStatus.ARCHIVED

    return SessionProjection(
        session_id=session_id,
        workspace_id=workspace_id,
        status=status,
        last_sequence=last_sequence,
        active_turn_id=active_turn_id,
        last_checkpoint_id=last_checkpoint_id,
        turn_count=len(seen_turn_ids) + anonymous_turns,
        pending_approval_ids=pending_approvals,
        artifact_ids=artifact_ids,
        total_input_units=total_input_units,
        total_output_units=total_output_units,
        total_estimated_cost_usd=total_estimated_cost_usd,
    )


def format_sse_event(event: AiEventRecord) -> str:
    """Format an append-only event record as a canonical Server-Sent Event frame."""
    data_json = event.model_dump_json()
    return f"id: {event.sequence}\nevent: {event.event_type.value}\ndata: {data_json}\n\n"
