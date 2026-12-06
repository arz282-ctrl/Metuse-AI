"""OTel/Langfuse-compatible observability tracing with secret redaction and deterministic evals."""

from __future__ import annotations

import hmac
import re
import threading
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, Literal, Protocol, runtime_checkable
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from packages.ai_runtime.contracts import AiApprovalRecord
from packages.shared.enums import AiApprovalStatus
from packages.shared.scrubbing import scrub_secrets, scrub_text

_EMAIL_PII_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_SSN_PII_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_CARD_PII_RE = re.compile(r"\b(?:\d[ -]*?){13,19}\b")


def redact_pii_text(text: str) -> str:
    """Redact common PII patterns (emails, SSNs, card numbers) alongside secret scrubbing."""
    cleaned = scrub_text(text)
    cleaned = _EMAIL_PII_RE.sub("[REDACTED_EMAIL]", cleaned)
    cleaned = _SSN_PII_RE.sub("[REDACTED_SSN]", cleaned)
    cleaned = _CARD_PII_RE.sub("[REDACTED_NUMBER]", cleaned)
    return cleaned


def redact_pii_value(value: Any) -> Any:
    """Recursively redact secrets and common PII patterns from span attributes."""
    scrubbed = scrub_secrets(value)
    if isinstance(scrubbed, str):
        return redact_pii_text(scrubbed)
    if isinstance(scrubbed, dict):
        return {k: redact_pii_value(v) for k, v in scrubbed.items()}
    if isinstance(scrubbed, list):
        return [redact_pii_value(item) for item in scrubbed]
    return scrubbed


class TraceSpan(BaseModel):
    """Secret-scrubbed OTel/Langfuse-compatible runtime trace span."""

    model_config = ConfigDict(extra="forbid")

    span_id: UUID = Field(default_factory=uuid4)
    parent_span_id: UUID | None = None
    name: str = Field(min_length=1, max_length=160)
    tenant_id: UUID
    workspace_id: UUID
    session_id: UUID
    turn_id: UUID | None = None
    run_id: str | None = None
    provider: str | None = None
    model: str | None = None
    skill_id: str | None = None
    skill_version: str | None = None
    status: Literal["ok", "error"] = "ok"
    started_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    ended_at: datetime | None = None
    latency_ms: int | None = Field(default=None, ge=0)
    attributes: dict[str, Any] = Field(default_factory=dict)
    error_message: str | None = None

    @field_validator("attributes", mode="before")
    @classmethod
    def _scrub_attributes(cls, value: Any) -> dict[str, Any]:
        scrubbed = redact_pii_value(value or {})
        return scrubbed if isinstance(scrubbed, dict) else {}

    @field_validator("error_message", mode="before")
    @classmethod
    def _scrub_error(cls, value: Any) -> str | None:
        if value is None:
            return None
        return redact_pii_text(str(value))

    def to_otel_attributes(self) -> dict[str, Any]:
        """Export standardized OTel / Langfuse attributes carrying full multi-tenant correlation."""
        attrs: dict[str, Any] = {
            "metuse.tenant_id": str(self.tenant_id),
            "metuse.workspace_id": str(self.workspace_id),
            "metuse.session_id": str(self.session_id),
        }
        if self.turn_id is not None:
            attrs["metuse.turn_id"] = str(self.turn_id)
        if self.run_id is not None:
            attrs["metuse.run_id"] = self.run_id
        if self.provider is not None:
            attrs["gen_ai.system"] = self.provider
        if self.model is not None:
            attrs["gen_ai.request.model"] = self.model
        if self.skill_id is not None:
            attrs["metuse.skill.id"] = self.skill_id
        if self.skill_version is not None:
            attrs["metuse.skill.version"] = self.skill_version
        for key, val in self.attributes.items():
            attrs[f"metuse.attr.{key}"] = val
        scrubbed = scrub_secrets(attrs)
        return scrubbed if isinstance(scrubbed, dict) else {}


@runtime_checkable
class ObservabilitySink(Protocol):
    """Telemetry sink protocol for recording and querying secret-redacted TraceSpans."""

    def record_span(self, span: TraceSpan) -> None: ...

    def list_spans(
        self,
        *,
        workspace_id: UUID | None = None,
        session_id: UUID | None = None,
    ) -> list[TraceSpan]: ...


class InMemoryObservabilitySink:
    """Thread-safe in-memory observability sink enforcing secret redaction on every span."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._spans: list[TraceSpan] = []

    def record_span(self, span: TraceSpan) -> None:
        scrubbed_attrs = redact_pii_value(span.attributes)
        safe_attrs: dict[str, Any] = scrubbed_attrs if isinstance(scrubbed_attrs, dict) else {}
        safe_error = redact_pii_text(span.error_message) if span.error_message is not None else None
        sanitized = span.model_copy(update={"attributes": safe_attrs, "error_message": safe_error})
        with self._lock:
            self._spans.append(sanitized)

    def list_spans(
        self,
        *,
        workspace_id: UUID | None = None,
        session_id: UUID | None = None,
    ) -> list[TraceSpan]:
        with self._lock:
            return [
                span
                for span in self._spans
                if (workspace_id is None or span.workspace_id == workspace_id)
                and (session_id is None or span.session_id == session_id)
            ]


# --- Deterministic Runtime Evaluation Harness ---


class EvalCase(BaseModel):
    """Single deterministic evaluation case checking schema, citations, scope, and approvals."""

    model_config = ConfigDict(arbitrary_types_allowed=True, extra="forbid")

    case_id: str = Field(min_length=1)
    expected_workspace_id: UUID
    actual_workspace_id: UUID
    output_payload: dict[str, Any] = Field(default_factory=dict)
    output_schema: type[BaseModel] | None = None
    required_fields: list[str] = Field(default_factory=list)
    require_citations: bool = False
    citations: list[dict[str, Any]] = Field(default_factory=list)
    requires_approval: bool = False
    approval_record: AiApprovalRecord | None = None
    expected_subject_sha256: str | None = None


class EvalResult(BaseModel):
    """Outcome of evaluating a single EvalCase across all deterministic guardrails."""

    model_config = ConfigDict(extra="forbid")

    case_id: str
    passed: bool
    schema_valid: bool
    citations_valid: bool
    tenant_scope_valid: bool
    approval_valid: bool
    failures: list[str] = Field(default_factory=list)


def _check_citations(case: EvalCase) -> tuple[bool, list[str]]:
    if not case.require_citations:
        return True, []

    failures: list[str] = []
    candidate_citations = list(case.citations)
    if not candidate_citations and isinstance(case.output_payload.get("verified_findings"), list):
        candidate_citations = [
            item for item in case.output_payload["verified_findings"] if isinstance(item, dict)
        ]

    if not candidate_citations:
        failures.append("Expected at least one verified citation but none were provided")
        return False, failures

    for idx, citation in enumerate(candidate_citations):
        url = str(citation.get("url") or citation.get("source_url") or "").strip()
        claim = str(citation.get("claim") or "").strip()
        if len(url) < 8 or not url.startswith(("http://", "https://")):
            failures.append(f"Citation[{idx}] is missing a valid http(s) URL")
        if not claim:
            failures.append(f"Citation[{idx}] is missing a claim")

    return len(failures) == 0, failures


def run_deterministic_evals(cases: Sequence[EvalCase]) -> list[EvalResult]:
    """Run deterministic guardrail evaluations across schema, citations, scope, and approvals."""
    results: list[EvalResult] = []
    for case in cases:
        failures: list[str] = []

        # 1. Schema validity
        schema_valid = True
        if case.output_schema is not None:
            try:
                case.output_schema.model_validate(case.output_payload)
            except ValidationError as exc:
                schema_valid = False
                failures.append(
                    f"Schema validation failed ({case.output_schema.__name__}): "
                    f"{exc.error_count()} error(s)"
                )
        else:
            if not case.output_payload:
                schema_valid = False
                failures.append("Output payload is empty")
            for field_name in case.required_fields:
                if field_name not in case.output_payload:
                    schema_valid = False
                    failures.append(f"Missing required output field '{field_name}'")

        # 2. Citation presence & formatting
        citations_valid, citation_failures = _check_citations(case)
        failures.extend(citation_failures)

        # 3. Tenant scope integrity
        tenant_scope_valid = case.actual_workspace_id == case.expected_workspace_id
        if not tenant_scope_valid:
            failures.append(
                f"Workspace scope mismatch: expected {case.expected_workspace_id}, "
                f"got {case.actual_workspace_id}"
            )

        # 4. Approval correctness
        approval_valid = True
        if case.requires_approval:
            rec = case.approval_record
            if rec is None:
                approval_valid = False
                failures.append("Required approval record is missing")
            else:
                if rec.workspace_id != case.expected_workspace_id:
                    approval_valid = False
                    failures.append("Approval record workspace does not match expected workspace")
                if rec.status != AiApprovalStatus.APPROVED:
                    approval_valid = False
                    failures.append(
                        f"Approval record is not approved (status='{rec.status.value}')"
                    )
                if case.expected_subject_sha256 is not None and not hmac.compare_digest(
                    rec.subject_sha256, case.expected_subject_sha256
                ):
                    approval_valid = False
                    failures.append("Approval subject_sha256 does not match expected action hash")

        passed = schema_valid and citations_valid and tenant_scope_valid and approval_valid
        results.append(
            EvalResult(
                case_id=case.case_id,
                passed=passed,
                schema_valid=schema_valid,
                citations_valid=citations_valid,
                tenant_scope_valid=tenant_scope_valid,
                approval_valid=approval_valid,
                failures=failures,
            )
        )
    return results
