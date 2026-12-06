"""Unit tests for private AI object storage pipeline and resilient Provider Runtime SPI/router."""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest

from packages.ai_runtime.contracts import (
    AiProviderAttemptRecord,
    ProviderPolicy,
    ProviderRequest,
    ProviderResult,
    TraceContext,
    compute_sha256,
)
from packages.ai_runtime.providers import (
    MuseProviderAdapter,
    ProviderAdapter,
    ProviderCapabilities,
    ProviderCatalog,
    ProviderCircuitBreaker,
    ProviderRouter,
    classify_provider_error,
)
from packages.ai_runtime.storage import (
    AiBlobStore,
    get_retention_policy_days,
    scan_orphan_blobs,
)
from packages.muse_adapter.client import MockMuseAdapter
from packages.shared.config import BaseAppSettings
from packages.shared.enums import (
    AiErrorClass,
    AiProviderAttemptStatus,
    AiRetentionClass,
    ErrorCode,
    MuseCapability,
)
from packages.shared.errors import (
    AuthenticationError,
    BadRequestError,
    BudgetExceededError,
    CancelledRuntimeError,
    ExternalServiceError,
    FatalRuntimeError,
    ProviderDisabledError,
    RetryableRuntimeError,
    SchemaInvalidRuntimeError,
    ValidationDomainError,
    WorkspaceAccessDeniedError,
)
from packages.storage.keys import build_ai_payload_key, validate_ai_storage_key
from packages.storage.s3 import InMemoryStorageBackend

pytestmark = pytest.mark.unit


# --- Helpers ---


class _ScriptedAdapter:
    """Deterministic ProviderAdapter stub for testing retry, circuit breaker, and fallback."""

    def __init__(
        self,
        name: str,
        *,
        outcomes: list[ProviderResult | Exception],
        model_id: str = "scripted-model-v1",
    ) -> None:
        self._name = name
        self._outcomes = list(outcomes)
        self._model_id = model_id
        self.calls: list[ProviderRequest] = []
        self._sessions: dict[UUID, str] = {}

    @property
    def provider_name(self) -> str:
        return self._name

    def start_or_resume_session(
        self,
        session_id: UUID,
        *,
        provider_state_ref: str | None = None,
    ) -> str:
        ref = provider_state_ref or f"{self._name}:session:{session_id}"
        self._sessions[session_id] = ref
        return ref

    def send_turn(self, request: ProviderRequest) -> ProviderResult:
        self.calls.append(request)
        if not self._outcomes:
            return ProviderResult(
                provider=self._name,
                model=self._model_id,
                capability=request.capability,
                content_json={"ok": True, "provider": self._name},
                input_units=100,
                output_units=50,
                estimated_cost_usd=Decimal("0.000500"),
                latency_ms=15,
                provider_state_ref=f"{self._name}:session:{request.trace.session_id}",
            )
        nxt = self._outcomes.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt

    def interrupt_turn(self, session_id: UUID, turn_id: UUID) -> bool:
        return session_id in self._sessions

    def respond_to_request(
        self,
        session_id: UUID,
        request_id: str,
        payload: dict[str, Any],
    ) -> None:
        return None

    def stop_session(self, session_id: UUID) -> None:
        self._sessions.pop(session_id, None)

    def has_session(self, session_id: UUID) -> bool:
        return session_id in self._sessions

    def get_context(self, session_id: UUID) -> dict[str, Any]:
        return {"provider": self._name, "session_id": str(session_id)}

    def compact(self, session_id: UUID, *, summary: str) -> str:
        ref = f"{self._name}:session:{session_id}:compact"
        self._sessions[session_id] = ref
        return ref


def _make_request(
    *,
    policy: ProviderPolicy,
    is_approved_external_action: bool = False,
    capability: str = MuseCapability.REASONING_STRUCTURED_OUTPUT.value,
    session_id: UUID | None = None,
    turn_id: UUID | None = None,
) -> ProviderRequest:
    ws_id = uuid4()
    return ProviderRequest(
        trace=TraceContext(
            tenant_id=ws_id,
            workspace_id=ws_id,
            session_id=session_id or uuid4(),
            turn_id=turn_id or uuid4(),
        ),
        capability=capability,
        system_policy="You are Musel, Metuse AI's structured creative assistant.",
        user_prompt="Generate a structured marketing brief for launch.",
        output_schema_id="metuse.writing_package.v1",
        policy=policy,
        is_approved_external_action=is_approved_external_action,
        metadata={"topic": "AI runtime launch", "brand_name": "Metuse"},
    )


# --- 1. AI Storage Key Layout & Security Guards ---


def test_ai_payload_key_layout_for_all_six_kinds() -> None:
    ws_id = uuid4()
    session_id = uuid4()
    turn_id = uuid4()
    ckpt_id = uuid4()
    event_id = uuid4()
    artifact_id = uuid4()
    asset_id = uuid4()
    digest = compute_sha256({"hello": "world"})

    turn_in = build_ai_payload_key(
        workspace_id=ws_id,
        session_id=session_id,
        kind="turn_input",
        turn_id=turn_id,
        sha256=digest,
    )
    assert turn_in == (
        f"workspaces/{ws_id}/ai/sessions/{session_id}/turns/{turn_id}/inputs/{digest}.json"
    )

    turn_out = build_ai_payload_key(
        workspace_id=ws_id,
        session_id=session_id,
        kind="turn_output",
        turn_id=turn_id,
        sha256=digest,
    )
    assert turn_out == (
        f"workspaces/{ws_id}/ai/sessions/{session_id}/turns/{turn_id}/outputs/{digest}.json"
    )

    ckpt = build_ai_payload_key(
        workspace_id=ws_id,
        session_id=session_id,
        kind="checkpoint",
        checkpoint_id=ckpt_id,
        sha256=digest,
    )
    assert ckpt == (
        f"workspaces/{ws_id}/ai/sessions/{session_id}/checkpoints/{ckpt_id}/{digest}.json"
    )

    event = build_ai_payload_key(
        workspace_id=ws_id,
        session_id=session_id,
        kind="event",
        event_id=event_id,
        sequence=7,
        sha256=digest,
    )
    assert event == f"workspaces/{ws_id}/ai/sessions/{session_id}/events/7-{event_id}/{digest}.json"

    artifact = build_ai_payload_key(
        workspace_id=ws_id,
        session_id=session_id,
        kind="artifact",
        artifact_id=artifact_id,
        sha256=digest,
    )
    assert artifact == (
        f"workspaces/{ws_id}/ai/sessions/{session_id}/artifacts/{artifact_id}/{digest}.json"
    )

    attachment = build_ai_payload_key(
        workspace_id=ws_id,
        session_id=session_id,
        kind="attachment",
        asset_id=asset_id,
    )
    assert attachment == (
        f"workspaces/{ws_id}/ai/sessions/{session_id}/attachments/{asset_id}/original"
    )

    for key in (turn_in, turn_out, ckpt, event, artifact, attachment):
        assert validate_ai_storage_key(key, expected_workspace_id=ws_id) == key
        assert (
            validate_ai_storage_key(
                key,
                expected_workspace_id=ws_id,
                expected_session_id=session_id,
            )
            == key
        )


def test_ai_storage_key_rejects_traversal_encoding_and_tenant_mismatch() -> None:
    ws_a, ws_b = uuid4(), uuid4()
    sess_a, sess_b = uuid4(), uuid4()
    art_id = uuid4()
    digest = compute_sha256("payload")

    valid_key = build_ai_payload_key(
        workspace_id=ws_a,
        session_id=sess_a,
        kind="artifact",
        artifact_id=art_id,
        sha256=digest,
    )

    # Cross-workspace & cross-session rejection
    with pytest.raises(BadRequestError):
        validate_ai_storage_key(valid_key, expected_workspace_id=ws_b)
    with pytest.raises(BadRequestError):
        validate_ai_storage_key(valid_key, expected_workspace_id=ws_a, expected_session_id=sess_b)

    # Path traversal, encoding, control characters, and malformed layout rejection
    bad_keys = [
        "",
        f" {valid_key} ",
        f"/{valid_key}",
        f"workspaces/{ws_a}/ai/sessions/{sess_a}/artifacts/../{art_id}/{digest}.json",
        f"workspaces/{ws_a}/ai/sessions/{sess_a}/artifacts/%2e%2e/{digest}.json",
        f"workspaces/{ws_a}/ai/sessions/{sess_a}/artifacts/%252e%252e/{digest}.json",
        f"workspaces/{ws_a}/ai/sessions/{sess_a}/artifacts/{art_id}\\{digest}.json",
        f"workspaces/{ws_a}/ai/sessions/{sess_a}/artifacts//{art_id}/{digest}.json",
        f"workspaces/{ws_a}/ai/sessions/{sess_a}/artifacts/{art_id}/{digest}.json\x00",
        f"workspaces/{ws_a}/ai/sessions/{sess_a}/unknown/{art_id}/{digest}.json",
        f"workspaces/{ws_a}/clients/{sess_a}/brand/{art_id}/logo.png",
    ]
    for bad in bad_keys:
        with pytest.raises(BadRequestError):
            validate_ai_storage_key(bad, expected_workspace_id=ws_a)

    # Invalid kind or SHA-256
    with pytest.raises(ValidationDomainError):
        build_ai_payload_key(
            workspace_id=ws_a,
            session_id=sess_a,
            kind="artifact",
            artifact_id=art_id,
            sha256="not-a-sha256",
        )
    with pytest.raises(ValidationDomainError):
        build_ai_payload_key(
            workspace_id=ws_a,
            session_id=sess_a,
            kind="invalid_kind",
            artifact_id=art_id,
            sha256=digest,
        )


# --- 2. Private AI Object Storage Pipeline ---


def test_blob_store_immutability_redaction_size_cap_and_cross_tenant_signed_url_denial() -> None:
    backend = InMemoryStorageBackend(bucket="metuse-ai-private")
    store = AiBlobStore(backend, max_payload_bytes=4096, preview_max_chars=40)

    ws_a, ws_b = uuid4(), uuid4()
    sess_a, sess_b = uuid4(), uuid4()
    turn_id = uuid4()

    payload = {
        "prompt": "A" * 120,
        "api_key": "sk-secret-value-1234567890abcdef",
        "nested": {"access_token": "EAA1234567890ABCDEF", "safe": "visible"},
    }
    blob_ref = store.write_json_blob(
        workspace_id=ws_a,
        session_id=sess_a,
        kind="turn_input",
        turn_id=turn_id,
        payload=payload,
        retention_class=AiRetentionClass.TRANSIENT_PAYLOAD,
    )

    assert blob_ref.bucket == "metuse-ai-private"
    assert blob_ref.key == (
        f"workspaces/{ws_a}/ai/sessions/{sess_a}/turns/{turn_id}/inputs/{blob_ref.sha256}.json"
    )
    assert blob_ref.size_bytes > 0
    # Redacted preview must scrub secrets and truncate long strings
    assert blob_ref.redacted_preview["api_key"] == "[REDACTED]"
    assert blob_ref.redacted_preview["nested"]["access_token"] == "[REDACTED]"
    assert blob_ref.redacted_preview["nested"]["safe"] == "visible"
    assert str(blob_ref.redacted_preview["prompt"]).endswith("...[truncated]")

    # Authorized workspace A gets a signed download URL
    signed = store.create_authorized_download_url(
        blob_ref.key,
        workspace_id=ws_a,
        session_id=sess_a,
        expires_in=300,
        download_filename="input.json",
    )
    assert signed.key == blob_ref.key
    assert signed.expires_in == 300

    # Workspace B MUST NEVER obtain a signed URL for Workspace A's key
    with pytest.raises(WorkspaceAccessDeniedError):
        store.create_authorized_download_url(blob_ref.key, workspace_id=ws_b)

    # Wrong session within same workspace must fail
    with pytest.raises(BadRequestError):
        store.create_authorized_download_url(
            blob_ref.key,
            workspace_id=ws_a,
            session_id=sess_b,
        )

    # Integrity verification succeeds on untampered bytes
    raw = store.read_and_verify_blob(
        blob_ref.key,
        workspace_id=ws_a,
        expected_sha256=blob_ref.sha256,
    )
    assert json.loads(raw.decode("utf-8"))["nested"]["safe"] == "visible"

    # Cross-tenant read must also be denied
    with pytest.raises(WorkspaceAccessDeniedError):
        store.read_and_verify_blob(
            blob_ref.key,
            workspace_id=ws_b,
            expected_sha256=blob_ref.sha256,
        )

    # Tampering with stored bytes triggers FatalRuntimeError on SHA-256 mismatch
    backend._objects[blob_ref.key] = (b'{"tampered":true}', "application/json")
    with pytest.raises(FatalRuntimeError, match="SHA-256"):
        store.read_and_verify_blob(
            blob_ref.key,
            workspace_id=ws_a,
            expected_sha256=blob_ref.sha256,
        )

    # Oversized payload raises AI_PAYLOAD_TOO_LARGE
    with pytest.raises(ValidationDomainError) as exc_info:
        store.write_json_blob(
            workspace_id=ws_a,
            session_id=sess_a,
            kind="turn_output",
            turn_id=turn_id,
            payload={"huge": "X" * 5000},
        )
    assert exc_info.value.code == ErrorCode.AI_PAYLOAD_TOO_LARGE


def test_blob_store_maybe_offload_threshold_and_attachment_mime_blocklist() -> None:
    backend = InMemoryStorageBackend()
    store = AiBlobStore(backend)
    ws_id, sess_id, event_id = uuid4(), uuid4(), uuid4()

    # Small payload remains inline (scrubbed) with no blob offloaded
    small_inline, small_ref, small_sha = store.maybe_offload_payload(
        {"msg": "short", "password": "top-secret-password"},
        workspace_id=ws_id,
        session_id=sess_id,
        kind="event",
        event_id=event_id,
        sequence=1,
        inline_max_bytes=512,
    )
    assert small_ref is None
    assert small_inline["msg"] == "short"
    assert small_inline["password"] == "[REDACTED]"
    assert len(small_sha) == 64

    # Large payload is offloaded to private storage and returns compact inline stub
    large_inline, large_ref, large_sha = store.maybe_offload_payload(
        {"body": "Z" * 2048, "api_key": "sk-secret-key-9876543210abcdef"},
        workspace_id=ws_id,
        session_id=sess_id,
        kind="event",
        event_id=event_id,
        sequence=2,
        inline_max_bytes=512,
        retention_class=AiRetentionClass.EVENT_PAYLOAD,
    )
    assert large_ref is not None
    assert large_sha == large_ref.sha256
    assert large_inline["offloaded"] is True
    assert large_inline["blob_key"] == large_ref.key
    assert large_inline["preview"]["api_key"] == "[REDACTED]"

    # Valid PNG attachment succeeds with SHA-256 verification
    png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
    asset_id = uuid4()
    att_ref = store.write_attachment_blob(
        workspace_id=ws_id,
        session_id=sess_id,
        asset_id=asset_id,
        data=png_bytes,
        content_type="image/png",
        filename="mockup.png",
        expected_sha256=compute_sha256(png_bytes),
    )
    assert att_ref.key == (
        f"workspaces/{ws_id}/ai/sessions/{sess_id}/attachments/{asset_id}/original"
    )
    assert att_ref.sha256 == compute_sha256(png_bytes)

    # Blocked MIME types (HTML, SVG, JS, executables) and spoofed magic bytes MUST fail
    blocked_cases: list[tuple[bytes, str, str]] = [
        (b"<!DOCTYPE html><html><script>alert(1)</script></html>", "text/html", "x.html"),
        (b"<svg xmlns='http://www.w3.org/2000/svg'></svg>", "image/svg+xml", "x.svg"),
        (b"console.log('xss')", "application/javascript", "x.js"),
        (b"MZ\x90\x00\x03\x00\x00\x00", "application/x-msdownload", "evil.exe"),
        (b"<svg><script>alert(1)</script></svg>", "image/png", "spoofed.png"),
        (b"<script>alert(1)</script>", "text/plain", "notes.txt"),
    ]
    for data, mime, fname in blocked_cases:
        with pytest.raises(ValidationDomainError):
            store.write_attachment_blob(
                workspace_id=ws_id,
                session_id=sess_id,
                asset_id=uuid4(),
                data=data,
                content_type=mime,
                filename=fname,
            )


def test_retention_policy_orphan_scanner_and_session_deletion_cascade() -> None:
    settings = BaseAppSettings(
        _env_file=None,
        ai_checkpoint_retention_days=30,
        ai_event_retention_days=90,
        ai_artifact_retention_days=365,
    )
    assert get_retention_policy_days(AiRetentionClass.TRANSIENT_PAYLOAD, settings) == 7
    assert get_retention_policy_days(AiRetentionClass.CHECKPOINT, settings) == 30
    assert get_retention_policy_days(AiRetentionClass.EVENT_PAYLOAD, settings) == 90
    assert get_retention_policy_days(AiRetentionClass.ATTACHMENT, settings) == 365
    assert get_retention_policy_days(AiRetentionClass.ARTIFACT, settings) == 365
    assert get_retention_policy_days(AiRetentionClass.AUDIT_REQUIRED, settings) >= 365

    backend = InMemoryStorageBackend()
    store = AiBlobStore(backend)
    ws_a, ws_b = uuid4(), uuid4()
    sess_a, sess_b = uuid4(), uuid4()

    ref_keep = store.write_json_blob(
        workspace_id=ws_a,
        session_id=sess_a,
        kind="checkpoint",
        checkpoint_id=uuid4(),
        payload={"step": 1},
    )
    ref_orphan = store.write_json_blob(
        workspace_id=ws_a,
        session_id=sess_a,
        kind="artifact",
        artifact_id=uuid4(),
        payload={"step": 2},
    )
    ref_other_ws = store.write_json_blob(
        workspace_id=ws_b,
        session_id=sess_b,
        kind="artifact",
        artifact_id=uuid4(),
        payload={"other": True},
    )

    orphans = scan_orphan_blobs(
        stored_keys=list(backend._objects.keys()),
        referenced_keys={ref_keep.key},
        workspace_id=ws_a,
    )
    assert orphans == [ref_orphan.key]
    assert ref_other_ws.key not in orphans

    # Atomic guard: attempting to delete a batch containing a cross-tenant key deletes NOTHING
    with pytest.raises(WorkspaceAccessDeniedError):
        store.delete_session_blobs(
            [ref_keep.key, ref_other_ws.key],
            workspace_id=ws_a,
            session_id=sess_a,
        )
    assert ref_keep.key in backend._objects
    assert ref_other_ws.key in backend._objects

    # Valid session deletion removes both blobs belonging to (ws_a, sess_a)
    deleted_count = store.delete_session_blobs(
        [ref_keep.key, ref_orphan.key, ref_orphan.key],
        workspace_id=ws_a,
        session_id=sess_a,
    )
    assert deleted_count == 2
    assert ref_keep.key not in backend._objects
    assert ref_orphan.key not in backend._objects
    assert ref_other_ws.key in backend._objects


# --- 3. MuseProviderAdapter Wrapping MockMuseAdapter ---


def test_muse_provider_adapter_lifecycle_and_interrupt_and_compact() -> None:
    adapter = MuseProviderAdapter(MockMuseAdapter())
    assert isinstance(adapter, ProviderAdapter)
    assert adapter.provider_name == "meta_muse_mock"

    entries = adapter.catalog_entries()
    assert len(entries) >= 3
    assert any(
        MuseCapability.REASONING_STRUCTURED_OUTPUT.value in spec.capabilities for spec in entries
    )

    session_id = uuid4()
    assert adapter.has_session(session_id) is False
    ref = adapter.start_or_resume_session(session_id)
    assert adapter.has_session(session_id) is True
    assert str(session_id) in ref

    turn_1 = uuid4()
    req = _make_request(
        policy=ProviderPolicy(primary_provider="meta_muse_mock"),
        session_id=session_id,
        turn_id=turn_1,
    )
    result = adapter.send_turn(req)
    assert result.provider == "meta_muse_mock"
    assert result.provider_state_ref == ref
    assert result.input_units > 0
    assert result.output_units > 0
    assert "hooks" in result.content_json

    adapter.respond_to_request(
        session_id,
        "req-1",
        {"approved": True, "api_key": "sk-secret-value-1234567890abcdef"},
    )
    ctx = adapter.get_context(session_id)
    assert ctx["turn_count"] == 1
    assert ctx["responses_count"] == 1

    # Interrupt a future turn and verify execution is rejected cleanly
    turn_2 = uuid4()
    assert adapter.interrupt_turn(session_id, turn_2) is True
    with pytest.raises(CancelledRuntimeError):
        adapter.send_turn(
            _make_request(
                policy=ProviderPolicy(primary_provider="meta_muse_mock"),
                session_id=session_id,
                turn_id=turn_2,
            )
        )

    # Compact session state
    compacted_ref = adapter.compact(session_id, summary="Completed launch copy brief.")
    assert "compact-1" in compacted_ref
    ctx_after = adapter.get_context(session_id)
    assert ctx_after["compaction_count"] == 1
    assert ctx_after["summary"] == "Completed launch copy brief."
    assert ctx_after["responses_count"] == 0

    # Health snapshot reflects healthy status after successful turn
    health = adapter.health_snapshot()
    assert health.healthy is True
    assert health.last_latency_ms == 12

    adapter.stop_session(session_id)
    assert adapter.has_session(session_id) is False


# --- 4. Error Classifier & Circuit Breaker ---


def test_classify_provider_error_categories() -> None:
    req = httpx.Request("POST", "https://api.meta.ai/v1/chat/completions")
    resp_429 = httpx.Response(429, headers={"Retry-After": "2"}, request=req)
    info_429 = classify_provider_error(
        httpx.HTTPStatusError("Rate limited", request=req, response=resp_429)
    )
    assert info_429.error_class == AiErrorClass.RETRYABLE
    assert info_429.fallback_eligible is True
    assert info_429.http_status == 429
    assert info_429.retry_after_seconds == 2.0

    info_503 = classify_provider_error(ExternalServiceError("Meta Muse upstream error (HTTP 503)"))
    assert info_503.error_class == AiErrorClass.RETRYABLE
    assert info_503.fallback_eligible is True
    assert info_503.http_status == 503

    info_timeout = classify_provider_error(TimeoutError("upstream timed out"))
    assert info_timeout.error_class == AiErrorClass.RETRYABLE
    assert info_timeout.fallback_eligible is True

    info_disabled = classify_provider_error(ProviderDisabledError("kill switch"))
    assert info_disabled.error_class == AiErrorClass.PROVIDER_DISABLED
    assert info_disabled.fallback_eligible is True

    info_schema = classify_provider_error(SchemaInvalidRuntimeError("invalid schema"))
    assert info_schema.error_class == AiErrorClass.SCHEMA_INVALID
    assert info_schema.fallback_eligible is False

    info_auth = classify_provider_error(AuthenticationError("bad api key"))
    assert info_auth.error_class == AiErrorClass.FATAL
    assert info_auth.fallback_eligible is False

    info_400 = classify_provider_error(
        ExternalServiceError("Meta Muse rejected request (HTTP 400)")
    )
    assert info_400.error_class == AiErrorClass.FATAL
    assert info_400.fallback_eligible is False
    assert info_400.http_status == 400


# --- 5. ProviderRouter: Backoff, Circuit Breaker, Kill Switch, Fallback, Ledger, & Invariant ---


def test_router_retries_429_and_5xx_with_backoff_and_records_accurate_ledger() -> None:
    sleeps: list[float] = []
    primary = _ScriptedAdapter(
        "primary",
        outcomes=[
            ExternalServiceError("Rate limited (HTTP 429)", details={"retry_after_seconds": 0.5}),
            ExternalServiceError("Upstream outage (HTTP 503)"),
            ProviderResult(
                provider="primary",
                model="muse-spark-reasoning",
                capability=MuseCapability.REASONING_STRUCTURED_OUTPUT.value,
                content_json={"status": "recovered"},
                input_units=200,
                output_units=120,
                estimated_cost_usd=Decimal("0.000840"),
                latency_ms=42,
            ),
        ],
    )
    router = ProviderRouter(
        adapters={"primary": primary},
        sleep_fn=sleeps.append,
        jitter_fn=lambda lo, hi: 0.05,
        base_backoff_seconds=0.25,
        max_backoff_seconds=2.0,
    )
    req = _make_request(
        policy=ProviderPolicy(
            primary_provider="primary",
            allowed_providers=["primary"],
            max_attempts=3,
        )
    )
    result, attempts = router.invoke(req)

    assert result.content_json == {"status": "recovered"}
    assert len(sleeps) == 2
    assert sleeps[0] == 0.5  # respected retry_after
    assert sleeps[1] > 0.25  # exponential backoff + deterministic jitter
    assert len(attempts) == 3
    assert [a.attempt_number for a in attempts] == [1, 2, 3]
    assert [a.status for a in attempts] == [
        AiProviderAttemptStatus.RETRYABLE_FAILURE,
        AiProviderAttemptStatus.RETRYABLE_FAILURE,
        AiProviderAttemptStatus.SUCCEEDED,
    ]
    assert attempts[0].error_code == ErrorCode.AI_RETRYABLE_ERROR.value
    assert attempts[2].usage["input_units"] == 200
    assert attempts[2].usage["output_units"] == 120
    assert len({a.request_sha256 for a in attempts}) == 1


def test_router_circuit_breaker_trips_routes_to_fallback_and_recovers_after_cooldown() -> None:
    now = [100.0]

    def fake_clock() -> float:
        return now[0]

    breaker = ProviderCircuitBreaker(failure_threshold=2, cooldown_seconds=30.0, clock=fake_clock)
    primary = _ScriptedAdapter(
        "primary",
        outcomes=[
            ExternalServiceError("Upstream error (HTTP 503)"),
            ExternalServiceError("Upstream error (HTTP 503)"),
            # After cooldown recovery, primary succeeds
            ProviderResult(
                provider="primary",
                model="muse-spark-reasoning",
                capability=MuseCapability.REASONING_STRUCTURED_OUTPUT.value,
                content_json={"from": "primary_recovered"},
                input_units=100,
                output_units=80,
                estimated_cost_usd=Decimal("0.000500"),
                latency_ms=20,
            ),
        ],
    )
    fallback = _ScriptedAdapter("fallback", outcomes=[])
    router = ProviderRouter(
        adapters={"primary": primary, "fallback": fallback},
        circuit_breaker=breaker,
        sleep_fn=lambda _s: None,
    )

    policy = ProviderPolicy(
        primary_provider="primary",
        allowed_providers=["primary", "fallback"],
        fallback_providers=["fallback"],
        max_attempts=3,
    )

    # First call: primary fails twice -> circuit opens -> falls back to fallback
    res1, attempts1 = router.invoke(_make_request(policy=policy))
    assert res1.provider == "fallback"
    assert breaker.state("primary") == "open"
    assert len(primary.calls) == 2
    assert len(fallback.calls) == 1
    assert attempts1[-1].provider == "fallback"
    assert attempts1[-1].status == AiProviderAttemptStatus.SUCCEEDED

    # Second call while circuit is open: primary is NOT called; routes straight to fallback
    res2, attempts2 = router.invoke(_make_request(policy=policy))
    assert res2.provider == "fallback"
    assert len(primary.calls) == 2
    assert len(fallback.calls) == 2
    assert attempts2[0].error_code == ErrorCode.SERVICE_UNAVAILABLE.value

    # Advance past cooldown -> half-open probe succeeds -> circuit closes
    now[0] += 35.0
    assert breaker.state("primary") == "half_open"
    res3, _ = router.invoke(_make_request(policy=policy))
    assert res3.provider == "primary"
    assert res3.content_json == {"from": "primary_recovered"}
    assert breaker.state("primary") == "closed"
    assert router.catalog.get_health("primary").healthy is True


def test_router_kill_switch_denied_models_allowed_providers_and_budget_guard() -> None:
    primary = _ScriptedAdapter("primary", outcomes=[], model_id="banned-model-x")
    fallback = _ScriptedAdapter("fallback", outcomes=[], model_id="safe-model-v1")
    catalog = ProviderCatalog(
        [
            ProviderCapabilities(
                provider="primary",
                model_id="banned-model-x",
                capabilities=(MuseCapability.REASONING_STRUCTURED_OUTPUT.value,),
            ),
            ProviderCapabilities(
                provider="fallback",
                model_id="safe-model-v1",
                capabilities=(MuseCapability.REASONING_STRUCTURED_OUTPUT.value,),
            ),
        ]
    )
    router = ProviderRouter(
        adapters={"primary": primary, "fallback": fallback},
        catalog=catalog,
        sleep_fn=lambda _s: None,
    )

    # 1. Kill switch on primary routes to fallback
    router.set_kill_switch("primary", True)
    res, attempts = router.invoke(
        _make_request(
            policy=ProviderPolicy(
                primary_provider="primary",
                allowed_providers=["primary", "fallback"],
                fallback_providers=["fallback"],
            )
        )
    )
    assert res.provider == "fallback"
    assert len(primary.calls) == 0
    assert attempts[0].error_code == ErrorCode.PROVIDER_DISABLED.value
    assert router.catalog.get_health("primary").status == "disabled"

    # 2. Denied model enforcement rejects execution even when kill switch is cleared
    router.set_kill_switch("primary", False)
    with pytest.raises(FatalRuntimeError, match="denied"):
        router.invoke(
            _make_request(
                policy=ProviderPolicy(
                    primary_provider="primary",
                    allowed_providers=["primary", "fallback"],
                    denied_models=["banned-model-x"],
                )
            )
        )
    assert len(primary.calls) == 0

    # 3. Unallowed primary provider is rejected immediately
    with pytest.raises(FatalRuntimeError) as exc_info:
        router.invoke(
            _make_request(
                policy=ProviderPolicy(
                    primary_provider="primary",
                    allowed_providers=["fallback"],
                )
            )
        )
    assert exc_info.value.code == ErrorCode.NO_ELIGIBLE_PROVIDER

    # 4. Budget check failure is never bypassed by fallback
    def budget_denied(_req: ProviderRequest, _prov: str) -> None:
        raise BudgetExceededError("Workspace AI budget exhausted")

    budget_router = ProviderRouter(
        adapters={"primary": primary, "fallback": fallback},
        budget_check_fn=budget_denied,
        sleep_fn=lambda _s: None,
    )
    sink: list[AiProviderAttemptRecord] = []
    with pytest.raises(BudgetExceededError):
        budget_router.invoke(
            _make_request(
                policy=ProviderPolicy(
                    primary_provider="primary",
                    allowed_providers=["primary", "fallback"],
                    fallback_providers=["fallback"],
                )
            ),
            attempt_sink=sink,
        )
    assert len(fallback.calls) == 1  # unchanged from earlier kill-switch test
    assert len(sink) == 1
    assert sink[0].error_code == ErrorCode.BUDGET_EXCEEDED.value


def test_router_strictly_refuses_silent_fallback_on_approved_external_action() -> None:
    """CRITICAL INVARIANT: never silently switch provider for approved external actions."""
    # Scenario A: Primary disabled by kill switch -> MUST refuse fallback
    primary_a = _ScriptedAdapter("primary", outcomes=[])
    fallback_a = _ScriptedAdapter("fallback", outcomes=[])
    router_a = ProviderRouter(
        adapters={"primary": primary_a, "fallback": fallback_a},
        kill_switches={"primary": True},
        sleep_fn=lambda _s: None,
    )
    policy_no_fallback = ProviderPolicy(
        primary_provider="primary",
        allowed_providers=["primary", "fallback"],
        fallback_providers=["fallback"],
        allow_fallback_on_approved_action=False,
        max_attempts=2,
    )
    with pytest.raises(ProviderDisabledError, match="approved external actions"):
        router_a.invoke(_make_request(policy=policy_no_fallback, is_approved_external_action=True))
    assert len(fallback_a.calls) == 0

    # Scenario B: Primary exhausts retryable 503 failures -> MUST refuse fallback
    primary_b = _ScriptedAdapter(
        "primary",
        outcomes=[
            ExternalServiceError("Upstream error (HTTP 503)"),
            ExternalServiceError("Upstream error (HTTP 503)"),
        ],
    )
    fallback_b = _ScriptedAdapter("fallback", outcomes=[])
    router_b = ProviderRouter(
        adapters={"primary": primary_b, "fallback": fallback_b},
        sleep_fn=lambda _s: None,
    )
    with pytest.raises(FatalRuntimeError, match="approved external actions"):
        router_b.invoke(_make_request(policy=policy_no_fallback, is_approved_external_action=True))
    assert len(primary_b.calls) == 2
    assert len(fallback_b.calls) == 0
    assert len(router_b.last_attempts) == 2

    # Scenario C: Primary circuit open -> MUST refuse fallback
    breaker = ProviderCircuitBreaker(failure_threshold=1, cooldown_seconds=60.0)
    breaker.record_failure("primary")
    assert breaker.state("primary") == "open"
    fallback_c = _ScriptedAdapter("fallback", outcomes=[])
    router_c = ProviderRouter(
        adapters={"primary": _ScriptedAdapter("primary", outcomes=[]), "fallback": fallback_c},
        circuit_breaker=breaker,
        sleep_fn=lambda _s: None,
    )
    with pytest.raises(ProviderDisabledError, match="approved external actions"):
        router_c.invoke(_make_request(policy=policy_no_fallback, is_approved_external_action=True))
    assert len(fallback_c.calls) == 0

    # Scenario D: Explicit allow_fallback_on_approved_action=True permits fallback
    policy_allow = policy_no_fallback.model_copy(update={"allow_fallback_on_approved_action": True})
    res, _ = router_c.invoke(_make_request(policy=policy_allow, is_approved_external_action=True))
    assert res.provider == "fallback"
    assert len(fallback_c.calls) == 1


def test_router_retryable_exhaustion_without_fallback_raises_retryable_runtime_error() -> None:
    primary = _ScriptedAdapter(
        "primary",
        outcomes=[
            RetryableRuntimeError("Transient overload"),
            RetryableRuntimeError("Transient overload"),
        ],
    )
    router = ProviderRouter(
        adapters={"primary": primary},
        sleep_fn=lambda _s: None,
    )
    with pytest.raises(RetryableRuntimeError):
        router.invoke(
            _make_request(
                policy=ProviderPolicy(
                    primary_provider="primary",
                    allowed_providers=["primary"],
                    max_attempts=2,
                )
            )
        )
    assert len(router.last_attempts) == 2
