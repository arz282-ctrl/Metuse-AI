"""End-to-end unit tests for Durable AI Runtime FastAPI endpoints, SSE streaming, and security."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from unittest.mock import MagicMock, patch
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from apps.api.main import create_app
from packages.auth import InMemorySessionStore, encode_hs256_token
from packages.shared.config import BaseAppSettings
from packages.shared.context import TenantContext
from packages.shared.enums import RoleName
from packages.storage import InMemoryStorageBackend

pytestmark = pytest.mark.unit

_JWT_SECRET = "metuse-durable-ai-runtime-test-jwt-secret-2026"


def _make_auth_header(user_id: UUID) -> dict[str, str]:
    token = encode_hs256_token(
        {"sub": str(user_id)},
        secret=_JWT_SECRET,
        ttl_seconds=3600,
    )
    return {"Authorization": f"Bearer {token}"}


def _build_client(
    *,
    durable_enabled: bool = True,
    tools_enabled: bool = True,
    approvals_enabled: bool = True,
) -> tuple[TestClient, InMemoryStorageBackend]:
    settings = BaseAppSettings(
        _env_file=None,
        app_env="test",
        app_jwt_secret=SecretStr(_JWT_SECRET),
        ai_runtime_durable=durable_enabled,
        ai_runtime_tools=tools_enabled,
        ai_runtime_approvals=approvals_enabled,
    )
    storage = InMemoryStorageBackend(bucket="metuse-test")
    fake_session_factory = MagicMock()
    app = create_app(
        settings=settings,
        session_factory=fake_session_factory,
        session_store=InMemorySessionStore(),
        storage=storage,
        enable_db=False,
    )
    return TestClient(app), storage


@contextmanager
def _mock_tenant_transactions(
    role_by_workspace: dict[UUID, RoleName],
) -> Iterator[None]:
    @contextmanager
    def _fake_tx(
        _factory: Any,
        *,
        user_id: UUID,
        workspace_id: UUID,
        request_id: UUID | None = None,
    ) -> Iterator[tuple[Any, TenantContext]]:
        role = role_by_workspace.get(workspace_id, RoleName.AGENCY_OWNER)
        ctx = TenantContext(
            workspace_id=workspace_id,
            user_id=user_id,
            role_name=role,
            request_id=request_id or uuid4(),
        )
        yield MagicMock(), ctx

    with (
        patch("apps.api.routes.ai_sessions.tenant_transaction", side_effect=_fake_tx),
        patch("apps.api.routes.ai_events.tenant_transaction", side_effect=_fake_tx),
        patch("apps.api.routes.ai_approvals.tenant_transaction", side_effect=_fake_tx),
    ):
        yield


def test_durable_runtime_feature_flag_disabled_blocks_requests() -> None:
    client, _ = _build_client(durable_enabled=False)
    ws_id = uuid4()
    user_id = uuid4()
    with _mock_tenant_transactions({ws_id: RoleName.AGENCY_OWNER}):
        resp = client.post(
            f"/api/v1/workspaces/{ws_id}/ai/sessions",
            headers=_make_auth_header(user_id),
            json={"title": "Should Fail"},
        )
    assert resp.status_code == 503
    assert resp.json()["error"]["code"] == "AI_RUNTIME_DISABLED"


def test_full_durable_session_turn_events_sse_checkpoints_and_compaction() -> None:
    client, _ = _build_client(durable_enabled=True, tools_enabled=True)
    ws_id = uuid4()
    user_id = uuid4()
    headers = _make_auth_header(user_id)

    with _mock_tenant_transactions({ws_id: RoleName.AGENCY_OWNER}):
        # 1. Create session
        create_resp = client.post(
            f"/api/v1/workspaces/{ws_id}/ai/sessions",
            headers=headers,
            json={"title": "Q4 Launch Campaign"},
        )
        assert create_resp.status_code == 201
        session_id = create_resp.json()["id"]
        assert create_resp.json()["last_sequence"] == 1

        # 2. Submit idempotent turn (repeat returns same turn without duplicating)
        turn_headers = {**headers, "Idempotency-Key": "idem-turn-001"}
        turn_body = {"message": "Plan our Instagram Reels growth sprint for Q4."}
        t1 = client.post(
            f"/api/v1/workspaces/{ws_id}/ai/sessions/{session_id}/turns",
            headers=turn_headers,
            json=turn_body,
        )
        assert t1.status_code == 201
        t2 = client.post(
            f"/api/v1/workspaces/{ws_id}/ai/sessions/{session_id}/turns",
            headers=turn_headers,
            json=turn_body,
        )
        assert t2.status_code == 201
        assert t1.json()["turn"]["id"] == t2.json()["turn"]["id"]

        # 3. Submit specialist durable turn (research)
        spec_resp = client.post(
            f"/api/v1/workspaces/{ws_id}/ai/sessions/{session_id}/turns",
            headers={**headers, "Idempotency-Key": "idem-spec-001"},
            json={"message": "Short-form video retention hooks", "task_type": "research"},
        )
        assert spec_resp.status_code == 201
        assert spec_resp.json()["artifact"]["schema_id"] == "metuse.research_report.v1"

        # 4. Event replay with ?after cursor
        replay_all = client.get(
            f"/api/v1/workspaces/{ws_id}/ai/sessions/{session_id}/events?after=0",
            headers=headers,
        )
        assert replay_all.status_code == 200
        all_events = replay_all.json()["events"]
        assert len(all_events) >= 5
        assert replay_all.json()["has_gap"] is False
        mid_seq = all_events[2]["sequence"]

        replay_after = client.get(
            f"/api/v1/workspaces/{ws_id}/ai/sessions/{session_id}/events?after={mid_seq}",
            headers=headers,
        )
        assert replay_after.status_code == 200
        assert all(ev["sequence"] > mid_seq for ev in replay_after.json()["events"])

        # 5. SSE stream endpoint
        sse_resp = client.get(
            f"/api/v1/workspaces/{ws_id}/ai/sessions/{session_id}/events/stream?after=0",
            headers=headers,
        )
        assert sse_resp.status_code == 200
        assert "text/event-stream" in sse_resp.headers["content-type"]
        assert "event: session_created" in sse_resp.text
        assert "id: 1" in sse_resp.text

        # 6. Checkpoints, context, and compaction
        cp_resp = client.get(
            f"/api/v1/workspaces/{ws_id}/ai/sessions/{session_id}/checkpoints",
            headers=headers,
        )
        assert cp_resp.status_code == 200
        assert len(cp_resp.json()) >= 2

        ctx_resp = client.get(
            f"/api/v1/workspaces/{ws_id}/ai/sessions/{session_id}/context",
            headers=headers,
        )
        assert ctx_resp.status_code == 200
        assert ctx_resp.json()["max_context_units"] >= 1000

        compact_resp = client.post(
            f"/api/v1/workspaces/{ws_id}/ai/sessions/{session_id}/compact",
            headers=headers,
        )
        assert compact_resp.status_code == 200
        assert compact_resp.json()["checkpoint"]["checkpoint_type"] == "compaction"

        # 7. Operator health
        health_resp = client.get(
            f"/api/v1/workspaces/{ws_id}/ai/health",
            headers=headers,
        )
        assert health_resp.status_code == 200
        assert health_resp.json()["durable_enabled"] is True
        assert len(health_resp.json()["providers"]) >= 1

        # 8. Delete session cascade
        del_resp = client.delete(
            f"/api/v1/workspaces/{ws_id}/ai/sessions/{session_id}",
            headers=headers,
        )
        assert del_resp.status_code == 200
        assert del_resp.json()["status"] == "archived"


def test_tool_approval_pause_exact_hash_resolve_and_cross_tenant_isolation() -> None:
    client, _ = _build_client(durable_enabled=True, tools_enabled=True, approvals_enabled=True)
    ws_a = uuid4()
    ws_b = uuid4()
    user_a = uuid4()
    user_b = uuid4()
    headers_a = _make_auth_header(user_a)
    headers_b = _make_auth_header(user_b)

    with _mock_tenant_transactions({ws_a: RoleName.AGENCY_OWNER, ws_b: RoleName.AGENCY_OWNER}):
        session_id = client.post(
            f"/api/v1/workspaces/{ws_a}/ai/sessions",
            headers=headers_a,
            json={"title": "Publishing Approval Flow"},
        ).json()["id"]

        # Trigger approval-gated tool (publish.execute_post)
        turn_resp = client.post(
            f"/api/v1/workspaces/{ws_a}/ai/sessions/{session_id}/turns",
            headers={**headers_a, "Idempotency-Key": "idem-pub-001"},
            json={
                "message": "Publish approved reel to Instagram",
                "tool_request": {
                    "tool_name": "publish.execute_post",
                    "arguments": {
                        "content_item_id": str(uuid4()),
                        "channel": "instagram",
                    },
                    "idempotency_key": "tool-pub-001",
                },
            },
        )
        assert turn_resp.status_code == 201
        payload = turn_resp.json()
        assert payload["turn"]["status"] == "waiting_approval"
        approval = payload["pending_approval"]
        assert approval is not None
        approval_id = approval["id"]
        subject_sha = approval["subject_sha256"]

        # Cross-tenant Workspace B cannot read session or resolve Workspace A's approval
        cross_session = client.get(
            f"/api/v1/workspaces/{ws_b}/ai/sessions/{session_id}",
            headers=headers_b,
        )
        assert cross_session.status_code == 403

        cross_resolve = client.post(
            f"/api/v1/workspaces/{ws_b}/ai/approvals/{approval_id}/resolve",
            headers=headers_b,
            json={"decision": "approved", "expected_subject_sha256": subject_sha},
        )
        assert cross_resolve.status_code == 403

        # Wrong subject hash is rejected (version binding)
        bad_hash = client.post(
            f"/api/v1/workspaces/{ws_a}/ai/approvals/{approval_id}/resolve",
            headers=headers_a,
            json={"decision": "approved", "expected_subject_sha256": "0" * 64},
        )
        assert bad_hash.status_code == 409
        assert bad_hash.json()["error"]["code"] == "AI_APPROVAL_SUBJECT_MISMATCH"

        # Exact subject hash approves and resumes execution to completion
        good_resolve = client.post(
            f"/api/v1/workspaces/{ws_a}/ai/approvals/{approval_id}/resolve",
            headers=headers_a,
            json={
                "decision": "approved",
                "review_notes": "Verified exact creative version",
                "expected_subject_sha256": subject_sha,
            },
        )
        assert good_resolve.status_code == 200
        assert good_resolve.json()["approval"]["status"] == "approved"
        assert good_resolve.json()["resumed_session"]["status"] == "active"
        event_types = [ev["event_type"] for ev in good_resolve.json()["events"]]
        assert "approval_resolved" in event_types
        assert "tool_completed" in event_types
        assert "turn_completed" in event_types

        # Cross-tenant signed blob download URL denial
        cross_blob = client.post(
            f"/api/v1/workspaces/{ws_a}/ai/sessions/{session_id}/blobs/download-url",
            headers=headers_a,
            json={
                "blob_key": (
                    f"workspaces/{ws_b}/ai/sessions/{session_id}/artifacts/"
                    f"{uuid4()}/{'a' * 64}.json"
                )
            },
        )
        assert cross_blob.status_code == 403
