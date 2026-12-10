"""TDD tests for Vercel Workflows -> FastAPI default system-of-record callback endpoints."""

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

_JWT_SECRET = "metuse-durable-ai-workflow-callback-jwt-secret-2026"
_WORKFLOW_TOKEN = "metuse-vercel-workflow-service-token-2026"


def _make_user_auth(user_id: UUID) -> dict[str, str]:
    token = encode_hs256_token(
        {"sub": str(user_id)},
        secret=_JWT_SECRET,
        ttl_seconds=3600,
    )
    return {"Authorization": f"Bearer {token}"}


def _make_workflow_headers(
    *,
    workspace_id: UUID,
    session_id: UUID,
    idempotency_key: str,
    token: str = _WORKFLOW_TOKEN,
    turn_id: UUID | None = None,
) -> dict[str, str]:
    headers = {
        "Authorization": f"Bearer {token}",
        "X-Metuse-Workflow-Run-Id": "wf-run-001",
        "X-Metuse-Deployment-Id": "dpl-vercel-001",
        "X-Metuse-Workspace-Id": str(workspace_id),
        "X-Metuse-Session-Id": str(session_id),
        "Idempotency-Key": idempotency_key,
    }
    if turn_id is not None:
        headers["X-Metuse-Turn-Id"] = str(turn_id)
    return headers


def _build_client(
    *,
    workflow_token: str = _WORKFLOW_TOKEN,
    durable_enabled: bool = True,
    tools_enabled: bool = True,
    approvals_enabled: bool = True,
) -> tuple[TestClient, InMemoryStorageBackend]:
    settings = BaseAppSettings(
        _env_file=None,
        app_env="test",
        app_jwt_secret=SecretStr(_JWT_SECRET),
        vercel_workflow_token=SecretStr(workflow_token),
        ai_runtime_durable=durable_enabled,
        ai_runtime_tools=tools_enabled,
        ai_runtime_approvals=approvals_enabled,
    )
    storage = InMemoryStorageBackend(bucket="metuse-test")
    app = create_app(
        settings=settings,
        session_factory=MagicMock(),
        session_store=InMemorySessionStore(),
        storage=storage,
        enable_db=False,
    )
    return TestClient(app), storage


@contextmanager
def _mock_tenant_transactions(role_by_workspace: dict[UUID, RoleName]) -> Iterator[None]:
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


def _create_session(client: TestClient, workspace_id: UUID, user_id: UUID) -> UUID:
    resp = client.post(
        f"/api/v1/workspaces/{workspace_id}/ai/sessions",
        headers=_make_user_auth(user_id),
        json={"title": "Vercel Workflow Callback Session"},
    )
    assert resp.status_code == 201, resp.text
    return UUID(resp.json()["id"])


def test_workflow_callbacks_reject_missing_or_invalid_service_token() -> None:
    client, _ = _build_client()
    ws_id = uuid4()
    user_id = uuid4()
    with _mock_tenant_transactions({ws_id: RoleName.AGENCY_OWNER}):
        session_id = _create_session(client, ws_id, user_id)

        no_auth = client.post(
            f"/api/v1/workspaces/{ws_id}/ai/sessions/{session_id}/events",
            json={
                "event_type": "turn_started",
                "source": "workflow",
                "visibility": "user",
                "payload": {"turn_number": 1},
            },
        )
        assert no_auth.status_code == 401

        bad_auth = client.post(
            f"/api/v1/workspaces/{ws_id}/ai/sessions/{session_id}/events",
            headers=_make_workflow_headers(
                workspace_id=ws_id,
                session_id=session_id,
                idempotency_key="evt-bad-token",
                token="wrong-secret-token",
            ),
            json={
                "event_type": "turn_started",
                "source": "workflow",
                "visibility": "user",
                "payload": {"turn_number": 1},
            },
        )
        assert bad_auth.status_code == 401


def test_workflow_persist_event_callback_is_idempotent_and_enforces_workspace_scope() -> None:
    client, _ = _build_client()
    ws_a = uuid4()
    ws_b = uuid4()
    user_id = uuid4()
    turn_id = uuid4()

    with _mock_tenant_transactions({ws_a: RoleName.AGENCY_OWNER, ws_b: RoleName.AGENCY_OWNER}):
        session_id = _create_session(client, ws_a, user_id)
        headers = _make_workflow_headers(
            workspace_id=ws_a,
            session_id=session_id,
            turn_id=turn_id,
            idempotency_key="wf-run-001:turn_started",
        )
        body = {
            "turn_id": str(turn_id),
            "event_type": "turn_started",
            "source": "workflow",
            "visibility": "user",
            "payload": {"turn_number": 1, "capability": "reasoning_structured_output"},
        }

        first = client.post(
            f"/api/v1/workspaces/{ws_a}/ai/sessions/{session_id}/events",
            headers=headers,
            json=body,
        )
        assert first.status_code == 201, first.text
        first_json = first.json()
        assert first_json["sequence"] == 2  # sequence 1 is session_created

        retry = client.post(
            f"/api/v1/workspaces/{ws_a}/ai/sessions/{session_id}/events",
            headers=headers,
            json=body,
        )
        assert retry.status_code == 201, retry.text
        assert retry.json()["event_id"] == first_json["event_id"]
        assert retry.json()["sequence"] == first_json["sequence"]

        # Cross-workspace attempt against ws_b must be denied
        cross_ws = client.post(
            f"/api/v1/workspaces/{ws_b}/ai/sessions/{session_id}/events",
            headers=_make_workflow_headers(
                workspace_id=ws_b,
                session_id=session_id,
                idempotency_key="wf-cross-ws",
            ),
            json=body,
        )
        assert cross_ws.status_code == 403


def test_workflow_stage_input_and_provider_call_roundtrip_via_blob_refs() -> None:
    client, _ = _build_client()
    ws_id = uuid4()
    user_id = uuid4()
    turn_id = uuid4()
    tool_call_id = uuid4()

    with _mock_tenant_transactions({ws_id: RoleName.AGENCY_OWNER}):
        session_id = _create_session(client, ws_id, user_id)

        staged = client.post(
            f"/api/v1/workspaces/{ws_id}/ai/sessions/{session_id}/turns/{turn_id}/stage-input",
            headers=_make_workflow_headers(
                workspace_id=ws_id,
                session_id=session_id,
                turn_id=turn_id,
                idempotency_key="stage-turn-1",
            ),
            json={
                "user_message": "Draft a Q4 launch brief and prepare a social post.",
                "tool_requests": [
                    {
                        "tool_call_id": str(tool_call_id),
                        "tool_name": "content.draft_brief",
                        "tool_version": "1.0.0",
                        "requested_scope": ["content.write"],
                        "arguments": {
                            "campaign_name": "Q4 Launch",
                            "objective": "Awareness",
                            "channels": ["instagram"],
                        },
                        "idempotency_key": "tool-draft-1",
                    }
                ],
            },
        )
        assert staged.status_code == 201, staged.text
        staged_json = staged.json()
        prompt_blob = staged_json["prompt_blob_ref"]
        assert len(prompt_blob["sha256"]) == 64
        assert len(staged_json["planned_tools"]) == 1

        provider_headers = _make_workflow_headers(
            workspace_id=ws_id,
            session_id=session_id,
            turn_id=turn_id,
            idempotency_key="wf-run-001:provider:turn-1",
        )
        provider_body = {
            "session_id": str(session_id),
            "turn_id": str(turn_id),
            "capability": "reasoning_structured_output",
            "output_schema_id": "metuse.writing_package.v1",
            "prompt_version": "1.0.0",
            "prompt_blob_ref": prompt_blob,
            "request_sha256": staged_json["request_sha256"],
            "primary_provider": "meta_muse",
            "is_approved_external_action": False,
            "workflow_run_id": "wf-run-001",
            "deployment_id": "dpl-vercel-001",
            "attempt_number": 1,
        }

        prov = client.post(
            f"/api/v1/workspaces/{ws_id}/ai/sessions/{session_id}/turns/{turn_id}/provider-call",
            headers=provider_headers,
            json=provider_body,
        )
        assert prov.status_code == 200, prov.text
        prov_json = prov.json()
        assert len(prov_json["response_sha256"]) == 64
        assert prov_json["response_blob_ref"]["sha256"] == prov_json["response_sha256"]
        assert len(prov_json["planned_tools"]) == 1
        assert prov_json["planned_tools"][0]["toolName"] == "content.draft_brief"

        # Retry with same Idempotency-Key returns identical response blob digest
        prov_retry = client.post(
            f"/api/v1/workspaces/{ws_id}/ai/sessions/{session_id}/turns/{turn_id}/provider-call",
            headers=provider_headers,
            json=provider_body,
        )
        assert prov_retry.status_code == 200
        assert prov_retry.json()["response_sha256"] == prov_json["response_sha256"]


def test_workflow_execute_tool_callback_pauses_for_exact_hash_approval_then_executes() -> None:
    client, _ = _build_client()
    ws_id = uuid4()
    user_id = uuid4()
    turn_id = uuid4()
    tool_call_id = uuid4()

    with _mock_tenant_transactions({ws_id: RoleName.AGENCY_OWNER}):
        session_id = _create_session(client, ws_id, user_id)

        staged = client.post(
            f"/api/v1/workspaces/{ws_id}/ai/sessions/{session_id}/turns/{turn_id}/stage-input",
            headers=_make_workflow_headers(
                workspace_id=ws_id,
                session_id=session_id,
                turn_id=turn_id,
                idempotency_key="stage-publish-tool",
            ),
            json={
                "user_message": "Publish item-42 to Instagram.",
                "tool_requests": [
                    {
                        "tool_call_id": str(tool_call_id),
                        "tool_name": "publish.execute_post",
                        "tool_version": "1.0.0",
                        "requested_scope": ["publish.execute"],
                        "arguments": {
                            "content_item_id": "item-42",
                            "channel": "instagram_reels",
                            "scheduled_for": "2026-12-15T10:00:00Z",
                        },
                        "idempotency_key": "publish-item-42",
                    }
                ],
            },
        )
        assert staged.status_code == 201, staged.text
        planned = staged.json()["planned_tools"][0]

        first_exec = client.post(
            f"/api/v1/workspaces/{ws_id}/ai/tool-calls/{tool_call_id}/execute",
            headers=_make_workflow_headers(
                workspace_id=ws_id,
                session_id=session_id,
                turn_id=turn_id,
                idempotency_key="exec-publish-pre-approval",
            ),
            json={
                "session_id": str(session_id),
                "turn_id": str(turn_id),
                "tool_call_id": str(tool_call_id),
                "tool_name": "publish.execute_post",
                "tool_version": "1.0.0",
                "requested_scope": ["publish.execute"],
                "input_blob_ref": planned["inputBlobRef"],
                "input_sha256": planned["inputSha256"],
                "approval_id": None,
                "approved_subject_sha256": None,
                "workflow_run_id": "wf-run-001",
                "deployment_id": "dpl-vercel-001",
            },
        )
        assert first_exec.status_code == 200, first_exec.text
        first_data = first_exec.json()
        assert first_data["status"] == "approval_required"
        approval_id = first_data["approval_id"]
        subject_sha256 = first_data["subject_sha256"]
        assert len(subject_sha256) == 64

        # Human reviewer approves via standard FastAPI user endpoint
        resolved = client.post(
            f"/api/v1/workspaces/{ws_id}/ai/approvals/{approval_id}/resolve",
            headers=_make_user_auth(user_id),
            json={
                "decision": "approved",
                "review_notes": "Approved for Instagram launch",
                "expected_subject_sha256": subject_sha256,
            },
        )
        assert resolved.status_code == 200, resolved.text

        # Tampered subject hash must fail with 409 Conflict
        tampered_exec = client.post(
            f"/api/v1/workspaces/{ws_id}/ai/tool-calls/{tool_call_id}/execute",
            headers=_make_workflow_headers(
                workspace_id=ws_id,
                session_id=session_id,
                turn_id=turn_id,
                idempotency_key="exec-publish-tampered",
            ),
            json={
                "session_id": str(session_id),
                "turn_id": str(turn_id),
                "tool_call_id": str(tool_call_id),
                "tool_name": "publish.execute_post",
                "tool_version": "1.0.0",
                "requested_scope": ["publish.execute"],
                "input_blob_ref": planned["inputBlobRef"],
                "input_sha256": planned["inputSha256"],
                "approval_id": approval_id,
                "approved_subject_sha256": "0" * 64,
                "workflow_run_id": "wf-run-001",
                "deployment_id": "dpl-vercel-001",
            },
        )
        assert tampered_exec.status_code == 409
        assert tampered_exec.json()["error"]["code"] == "AI_APPROVAL_SUBJECT_MISMATCH"

        # Valid approved resume succeeds and writes result BlobRef
        resumed_exec = client.post(
            f"/api/v1/workspaces/{ws_id}/ai/tool-calls/{tool_call_id}/execute",
            headers=_make_workflow_headers(
                workspace_id=ws_id,
                session_id=session_id,
                turn_id=turn_id,
                idempotency_key="exec-publish-post-approval",
            ),
            json={
                "session_id": str(session_id),
                "turn_id": str(turn_id),
                "tool_call_id": str(tool_call_id),
                "tool_name": "publish.execute_post",
                "tool_version": "1.0.0",
                "requested_scope": ["publish.execute"],
                "input_blob_ref": planned["inputBlobRef"],
                "input_sha256": planned["inputSha256"],
                "approval_id": approval_id,
                "approved_subject_sha256": subject_sha256,
                "workflow_run_id": "wf-run-001",
                "deployment_id": "dpl-vercel-001",
            },
        )
        assert resumed_exec.status_code == 200, resumed_exec.text
        resumed_data = resumed_exec.json()
        assert resumed_data["status"] == "succeeded"
        assert resumed_data["result_blob_ref"]["sha256"] == resumed_data["result_sha256"]
        assert resumed_data["redacted_preview"]["status"] == "published"
