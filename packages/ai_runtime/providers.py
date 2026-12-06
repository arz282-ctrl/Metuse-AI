"""Provider Runtime SPI, Muse adapter wrapper, circuit breaker, classifier, and resilient router."""

from __future__ import annotations

import json
import random
import re
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal, Protocol, runtime_checkable
from uuid import UUID, uuid4

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from packages.ai_runtime.contracts import (
    AiProviderAttemptRecord,
    ProviderErrorInfo,
    ProviderRequest,
    ProviderResult,
    compute_sha256,
)
from packages.muse_adapter.client import (
    MockMuseAdapter,
    MuseAdapter,
    MuseStructuredRequest,
)
from packages.shared.enums import (
    AiErrorClass,
    AiProviderAttemptStatus,
    ErrorCode,
    MuseCapability,
)
from packages.shared.errors import (
    ApprovalRequiredError,
    AuthenticationError,
    BadRequestError,
    BudgetExceededError,
    CancelledRuntimeError,
    CapabilityNotSupportedError,
    ExternalServiceError,
    FatalRuntimeError,
    MetuseError,
    NotFoundError,
    PermissionDeniedError,
    ProviderDisabledError,
    RetryableRuntimeError,
    SchemaInvalidRuntimeError,
    ServiceUnavailableError,
    ValidationDomainError,
)
from packages.shared.scrubbing import scrub_secrets, scrub_text

_HTTP_STATUS_RE = re.compile(r"\bHTTP\s+(\d{3})\b", re.IGNORECASE)


# --- Provider Capabilities, Health, and Catalog ---


class ProviderCapabilities(BaseModel):
    """Advertised capabilities, limits, and estimated unit pricing for a provider model."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    provider: str = Field(min_length=1, max_length=64)
    model_id: str = Field(min_length=1, max_length=128)
    capabilities: tuple[str, ...] = Field(default_factory=tuple)
    context_window: int = Field(default=32_000, ge=1000)
    supports_structured_output: bool = True
    supports_tools: bool = False
    input_cost_per_1k_usd: Decimal = Field(default=Decimal("0"))
    output_cost_per_1k_usd: Decimal = Field(default=Decimal("0"))
    privacy_preserving_default: bool = True
    enabled: bool = True


class ProviderHealthSnapshot(BaseModel):
    """Point-in-time health and latency snapshot for a registered provider."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    provider: str = Field(min_length=1, max_length=64)
    healthy: bool = True
    status: Literal["healthy", "degraded", "open_circuit", "disabled"] = "healthy"
    consecutive_failures: int = Field(default=0, ge=0)
    last_latency_ms: int | None = Field(default=None, ge=0)
    avg_latency_ms: float | None = Field(default=None, ge=0.0)
    last_error_code: str | None = None
    last_checked_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


@dataclass
class _HealthTracker:
    provider: str
    healthy: bool = True
    status: Literal["healthy", "degraded", "open_circuit", "disabled"] = "healthy"
    consecutive_failures: int = 0
    last_latency_ms: int | None = None
    total_latency_ms: int = 0
    success_count: int = 0
    last_error_code: str | None = None
    last_checked_at: datetime | None = None

    def to_snapshot(self) -> ProviderHealthSnapshot:
        avg_latency: float | None = None
        if self.success_count > 0:
            avg_latency = round(self.total_latency_ms / self.success_count, 2)
        return ProviderHealthSnapshot(
            provider=self.provider,
            healthy=self.healthy,
            status=self.status,
            consecutive_failures=self.consecutive_failures,
            last_latency_ms=self.last_latency_ms,
            avg_latency_ms=avg_latency,
            last_error_code=self.last_error_code,
            last_checked_at=self.last_checked_at or datetime.now(UTC),
        )


class ProviderCatalog:
    """In-memory catalog tracking provider model capabilities, pricing, and health."""

    def __init__(self, specs: Iterable[ProviderCapabilities] = ()) -> None:
        self._specs: dict[tuple[str, str], ProviderCapabilities] = {}
        self._health: dict[str, _HealthTracker] = {}
        for spec in specs:
            self.register(spec)

    def register(self, spec: ProviderCapabilities) -> None:
        """Register or update a model capability specification."""
        self._specs[(spec.provider, spec.model_id)] = spec
        self._health.setdefault(spec.provider, _HealthTracker(provider=spec.provider))

    def list_capabilities(self, provider: str | None = None) -> list[ProviderCapabilities]:
        """Return enabled model capability specs, optionally filtered by provider."""
        items = [
            spec
            for spec in self._specs.values()
            if spec.enabled and (provider is None or spec.provider == provider)
        ]
        items.sort(key=lambda s: (s.provider, s.input_cost_per_1k_usd + s.output_cost_per_1k_usd))
        return items

    def resolve_model(
        self,
        provider: str,
        capability: str,
        *,
        preferred_model: str | None = None,
        denied_models: Iterable[str] = (),
    ) -> ProviderCapabilities | None:
        """Resolve the cheapest eligible model for a provider and capability."""
        denied = set(denied_models)
        candidates = [
            spec
            for spec in self._specs.values()
            if spec.enabled
            and spec.provider == provider
            and capability in spec.capabilities
            and spec.model_id not in denied
        ]
        if not candidates:
            return None
        if preferred_model is not None:
            for spec in candidates:
                if spec.model_id == preferred_model:
                    return spec
        candidates.sort(key=lambda s: s.input_cost_per_1k_usd + s.output_cost_per_1k_usd)
        return candidates[0]

    def has_capability_for_provider(self, provider: str, capability: str) -> bool:
        """Return True if any enabled catalog entry for provider advertises capability."""
        return any(
            spec.enabled and spec.provider == provider and capability in spec.capabilities
            for spec in self._specs.values()
        )

    def record_success(self, provider: str, *, latency_ms: int) -> ProviderHealthSnapshot:
        """Record a successful provider call and update health & latency metrics."""
        tracker = self._health.setdefault(provider, _HealthTracker(provider=provider))
        bounded_latency = max(0, int(latency_ms))
        tracker.healthy = True
        tracker.status = "healthy"
        tracker.consecutive_failures = 0
        tracker.last_latency_ms = bounded_latency
        tracker.total_latency_ms += bounded_latency
        tracker.success_count += 1
        tracker.last_error_code = None
        tracker.last_checked_at = datetime.now(UTC)
        return tracker.to_snapshot()

    def record_failure(
        self,
        provider: str,
        *,
        error_code: str,
        circuit_open: bool = False,
        disabled: bool = False,
    ) -> ProviderHealthSnapshot:
        """Record a provider failure and update health status."""
        tracker = self._health.setdefault(provider, _HealthTracker(provider=provider))
        tracker.consecutive_failures += 1
        tracker.last_error_code = error_code
        tracker.last_checked_at = datetime.now(UTC)
        if disabled:
            tracker.healthy = False
            tracker.status = "disabled"
        elif circuit_open:
            tracker.healthy = False
            tracker.status = "open_circuit"
        else:
            tracker.healthy = False
            tracker.status = "degraded"
        return tracker.to_snapshot()

    def get_health(self, provider: str) -> ProviderHealthSnapshot:
        """Return the current health snapshot for a provider."""
        tracker = self._health.setdefault(provider, _HealthTracker(provider=provider))
        return tracker.to_snapshot()

    def list_health(self) -> list[ProviderHealthSnapshot]:
        """Return health snapshots for all tracked providers."""
        return [self._health[provider].to_snapshot() for provider in sorted(self._health)]


# --- Provider Adapter SPI & Muse Wrapper ---


@runtime_checkable
class ProviderAdapter(Protocol):
    """Provider-independent runtime execution Service Provider Interface (SPI)."""

    @property
    def provider_name(self) -> str: ...

    def start_or_resume_session(
        self,
        session_id: UUID,
        *,
        provider_state_ref: str | None = None,
    ) -> str: ...

    def send_turn(self, request: ProviderRequest) -> ProviderResult: ...

    def interrupt_turn(self, session_id: UUID, turn_id: UUID) -> bool: ...

    def respond_to_request(
        self,
        session_id: UUID,
        request_id: str,
        payload: dict[str, Any],
    ) -> None: ...

    def stop_session(self, session_id: UUID) -> None: ...

    def has_session(self, session_id: UUID) -> bool: ...

    def get_context(self, session_id: UUID) -> dict[str, Any]: ...

    def compact(self, session_id: UUID, *, summary: str) -> str: ...


@dataclass
class _MuseSessionState:
    session_id: UUID
    provider_state_ref: str
    turn_count: int = 0
    active_turn_id: UUID | None = None
    interrupted_turns: set[UUID] | None = None
    responses: dict[str, dict[str, Any]] | None = None
    summary: str | None = None
    compaction_count: int = 0
    last_model: str | None = None
    last_capability: str | None = None
    last_latency_ms: int | None = None

    def __post_init__(self) -> None:
        if self.interrupted_turns is None:
            self.interrupted_turns = set()
        if self.responses is None:
            self.responses = {}


class MuseProviderAdapter:
    """ProviderAdapter implementation wrapping any existing MuseAdapter (Mock or Live)."""

    def __init__(
        self,
        adapter: MuseAdapter | None = None,
        *,
        provider_name: str | None = None,
        context_window: int = 128_000,
    ) -> None:
        self._adapter: MuseAdapter = adapter or MockMuseAdapter()
        if provider_name is not None:
            cleaned = provider_name.strip()
            if not cleaned:
                raise ValueError("provider_name must not be empty")
            self._provider_name = cleaned
        else:
            self._provider_name = (
                "meta_muse_mock" if isinstance(self._adapter, MockMuseAdapter) else "meta_muse"
            )
        self._context_window = max(1000, int(context_window))
        self._sessions: dict[UUID, _MuseSessionState] = {}
        self._health = _HealthTracker(provider=self._provider_name)

    @property
    def provider_name(self) -> str:
        return self._provider_name

    @property
    def inner_adapter(self) -> MuseAdapter:
        return self._adapter

    def catalog_entries(self) -> list[ProviderCapabilities]:
        """Expose underlying MuseAdapter capabilities as normalized ProviderCapabilities."""
        entries: list[ProviderCapabilities] = []
        for spec in self._adapter.list_capabilities():
            cap_values = tuple(sorted(cap.value for cap in spec.capabilities))
            entries.append(
                ProviderCapabilities(
                    provider=self._provider_name,
                    model_id=spec.model_id,
                    capabilities=cap_values,
                    context_window=self._context_window,
                    supports_structured_output=(
                        MuseCapability.REASONING_STRUCTURED_OUTPUT in spec.capabilities
                    ),
                    supports_tools=(MuseCapability.REASONING_TOOL_USE in spec.capabilities),
                    input_cost_per_1k_usd=spec.input_cost_per_1k_usd,
                    output_cost_per_1k_usd=spec.output_cost_per_1k_usd,
                    privacy_preserving_default=spec.privacy_preserving_default,
                    enabled=spec.enabled,
                )
            )
        return entries

    def health_snapshot(self) -> ProviderHealthSnapshot:
        """Return the adapter's current health snapshot."""
        return self._health.to_snapshot()

    def start_or_resume_session(
        self,
        session_id: UUID,
        *,
        provider_state_ref: str | None = None,
    ) -> str:
        """Start a new in-memory Muse session handle or resume an existing state reference."""
        existing = self._sessions.get(session_id)
        if existing is not None:
            if provider_state_ref:
                existing.provider_state_ref = provider_state_ref
            return existing.provider_state_ref

        ref = provider_state_ref or f"{self._provider_name}:session:{session_id}:v1"
        self._sessions[session_id] = _MuseSessionState(
            session_id=session_id,
            provider_state_ref=ref,
        )
        return ref

    def send_turn(self, request: ProviderRequest) -> ProviderResult:
        """Execute a structured turn via the wrapped MuseAdapter with session state tracking."""
        session_id = request.trace.session_id
        self.start_or_resume_session(session_id)
        state = self._sessions[session_id]

        turn_id = request.trace.turn_id
        if turn_id is not None and state.interrupted_turns and turn_id in state.interrupted_turns:
            raise CancelledRuntimeError(
                f"Turn '{turn_id}' was interrupted before provider invocation"
            )

        try:
            capability = MuseCapability(request.capability.strip().lower())
        except ValueError as exc:
            raise CapabilityNotSupportedError(
                f"Capability '{request.capability}' is not supported by '{self._provider_name}'",
                details={"requested_capability": request.capability},
            ) from exc

        metadata = dict(request.metadata)
        if state.summary:
            metadata.setdefault("context_summary", state.summary)

        muse_req = MuseStructuredRequest(
            capability=capability,
            system_policy=request.system_policy,
            user_prompt=request.user_prompt,
            output_schema_id=request.output_schema_id,
            prompt_version=request.prompt_version,
            temperature=request.temperature,
            metadata=metadata,
        )

        state.active_turn_id = turn_id
        try:
            resp = self._adapter.invoke_structured(muse_req)
        except Exception as exc:
            err_info = classify_provider_error(exc)
            self._health.consecutive_failures += 1
            self._health.last_error_code = err_info.error_code
            self._health.healthy = False
            self._health.status = (
                "disabled" if err_info.error_class == AiErrorClass.PROVIDER_DISABLED else "degraded"
            )
            self._health.last_checked_at = datetime.now(UTC)
            raise
        finally:
            state.active_turn_id = None

        state.turn_count += 1
        state.last_model = resp.model
        state.last_capability = resp.capability.value
        state.last_latency_ms = resp.latency_ms

        self._health.healthy = True
        self._health.status = "healthy"
        self._health.consecutive_failures = 0
        self._health.last_latency_ms = resp.latency_ms
        self._health.total_latency_ms += resp.latency_ms
        self._health.success_count += 1
        self._health.last_error_code = None
        self._health.last_checked_at = datetime.now(UTC)

        return ProviderResult(
            provider=self._provider_name,
            model=resp.model,
            capability=resp.capability.value,
            content_json=resp.content_json,
            input_units=resp.input_units,
            output_units=resp.output_units,
            estimated_cost_usd=resp.estimated_cost_usd,
            latency_ms=resp.latency_ms,
            prompt_version=resp.prompt_version,
            schema_version=resp.schema_version,
            provider_state_ref=state.provider_state_ref,
        )

    def interrupt_turn(self, session_id: UUID, turn_id: UUID) -> bool:
        """Mark a turn as interrupted within the session handle."""
        state = self._sessions.get(session_id)
        if state is None:
            return False
        if state.interrupted_turns is None:
            state.interrupted_turns = set()
        state.interrupted_turns.add(turn_id)
        if state.active_turn_id == turn_id:
            state.active_turn_id = None
        return True

    def respond_to_request(
        self,
        session_id: UUID,
        request_id: str,
        payload: dict[str, Any],
    ) -> None:
        """Attach a scrubbed tool/approval response payload to an active session."""
        state = self._sessions.get(session_id)
        if state is None:
            raise NotFoundError(f"Provider session '{session_id}' not found")
        if state.responses is None:
            state.responses = {}
        scrubbed = scrub_secrets(payload)
        state.responses[request_id] = scrubbed if isinstance(scrubbed, dict) else {}

    def stop_session(self, session_id: UUID) -> None:
        """Tear down and release in-memory session state."""
        self._sessions.pop(session_id, None)

    def has_session(self, session_id: UUID) -> bool:
        """Return True if a session handle is currently tracked."""
        return session_id in self._sessions

    def get_context(self, session_id: UUID) -> dict[str, Any]:
        """Return a safe, scrubbed copy of the tracked provider session context."""
        state = self._sessions.get(session_id)
        if state is None:
            raise NotFoundError(f"Provider session '{session_id}' not found")
        interrupted = sorted(str(t) for t in (state.interrupted_turns or set()))
        responses_count = len(state.responses or {})
        return {
            "provider": self._provider_name,
            "session_id": str(state.session_id),
            "provider_state_ref": state.provider_state_ref,
            "turn_count": state.turn_count,
            "compaction_count": state.compaction_count,
            "summary": state.summary,
            "last_model": state.last_model,
            "last_capability": state.last_capability,
            "last_latency_ms": state.last_latency_ms,
            "interrupted_turns": interrupted,
            "responses_count": responses_count,
        }

    def compact(self, session_id: UUID, *, summary: str) -> str:
        """Compact in-memory provider session state around a durable summary."""
        state = self._sessions.get(session_id)
        if state is None:
            raise NotFoundError(f"Provider session '{session_id}' not found")
        state.summary = scrub_text(summary.strip())
        state.compaction_count += 1
        state.responses = {}
        state.provider_state_ref = (
            f"{self._provider_name}:session:{session_id}:compact-{state.compaction_count}"
        )
        return state.provider_state_ref


# --- Error Classifier ---


def _extract_http_status(exc: Exception, explicit_status: int | None) -> int | None:
    if explicit_status is not None:
        return explicit_status
    if isinstance(exc, httpx.HTTPStatusError):
        return int(exc.response.status_code)
    if isinstance(exc, MetuseError):
        detail_status = exc.details.get("http_status")
        if isinstance(detail_status, int):
            return detail_status
    raw_attr = getattr(exc, "http_status", None)
    if isinstance(raw_attr, int):
        return raw_attr
    match = _HTTP_STATUS_RE.search(str(exc))
    if match is not None:
        return int(match.group(1))
    return None


def _extract_retry_after(exc: Exception, explicit_retry_after: float | None) -> float | None:
    if explicit_retry_after is not None:
        return max(0.0, float(explicit_retry_after))
    if isinstance(exc, httpx.HTTPStatusError):
        raw_header = exc.response.headers.get("Retry-After")
        if raw_header:
            try:
                return max(0.0, min(float(raw_header.strip()), 30.0))
            except ValueError:
                return None
    if isinstance(exc, MetuseError):
        detail_ra = exc.details.get("retry_after_seconds")
        if isinstance(detail_ra, (int, float)):
            return max(0.0, float(detail_ra))
    raw_attr = getattr(exc, "retry_after_seconds", None)
    if isinstance(raw_attr, (int, float)):
        return max(0.0, float(raw_attr))
    return None


def classify_provider_error(
    exc: Exception,
    *,
    http_status: int | None = None,
    retry_after: float | None = None,
) -> ProviderErrorInfo:
    """Classify a provider exception into retryable, disabled, schema-invalid, or fatal."""
    message = scrub_text(str(exc) or type(exc).__name__)
    status = _extract_http_status(exc, http_status)
    retry_after_val = _extract_retry_after(exc, retry_after)

    if isinstance(exc, ProviderDisabledError):
        return ProviderErrorInfo(
            error_class=AiErrorClass.PROVIDER_DISABLED,
            error_code=exc.code.value,
            message=message,
            http_status=status,
            retry_after_seconds=retry_after_val,
            fallback_eligible=True,
        )

    if isinstance(exc, CancelledRuntimeError):
        return ProviderErrorInfo(
            error_class=AiErrorClass.CANCELLED,
            error_code=exc.code.value,
            message=message,
            http_status=status,
            fallback_eligible=False,
        )

    if isinstance(exc, ApprovalRequiredError):
        return ProviderErrorInfo(
            error_class=AiErrorClass.APPROVAL_REQUIRED,
            error_code=exc.code.value,
            message=message,
            http_status=status,
            fallback_eligible=False,
        )

    if isinstance(exc, (SchemaInvalidRuntimeError, ValidationError, json.JSONDecodeError)):
        code = (
            exc.code.value
            if isinstance(exc, MetuseError)
            else ErrorCode.SCHEMA_VALIDATION_FAILED.value
        )
        return ProviderErrorInfo(
            error_class=AiErrorClass.SCHEMA_INVALID,
            error_code=code,
            message=message,
            http_status=status,
            fallback_eligible=False,
        )

    if isinstance(
        exc,
        (
            RetryableRuntimeError,
            ServiceUnavailableError,
            TimeoutError,
            ConnectionError,
            httpx.TimeoutException,
            httpx.TransportError,
        ),
    ):
        return ProviderErrorInfo(
            error_class=AiErrorClass.RETRYABLE,
            error_code=ErrorCode.AI_RETRYABLE_ERROR.value,
            message=message,
            http_status=status,
            retry_after_seconds=retry_after_val,
            fallback_eligible=True,
        )

    if status == 429 or (status is not None and 500 <= status <= 599):
        return ProviderErrorInfo(
            error_class=AiErrorClass.RETRYABLE,
            error_code=ErrorCode.AI_RETRYABLE_ERROR.value,
            message=message,
            http_status=status,
            retry_after_seconds=retry_after_val,
            fallback_eligible=True,
        )

    if isinstance(
        exc,
        (
            AuthenticationError,
            PermissionDeniedError,
            BadRequestError,
            FatalRuntimeError,
            CapabilityNotSupportedError,
            BudgetExceededError,
            ValidationDomainError,
        ),
    ):
        return ProviderErrorInfo(
            error_class=AiErrorClass.FATAL,
            error_code=exc.code.value,
            message=message,
            http_status=status if status is not None else exc.status_code,
            fallback_eligible=False,
        )

    if status is not None and 400 <= status < 500:
        code = (
            ErrorCode.UNAUTHORIZED.value
            if status == 401
            else ErrorCode.PERMISSION_DENIED.value
            if status == 403
            else ErrorCode.BAD_REQUEST.value
        )
        return ProviderErrorInfo(
            error_class=AiErrorClass.FATAL,
            error_code=code,
            message=message,
            http_status=status,
            fallback_eligible=False,
        )

    if isinstance(exc, ExternalServiceError):
        lowered = message.lower()
        if "non-json" in lowered or "non-object json" in lowered or "schema" in lowered:
            return ProviderErrorInfo(
                error_class=AiErrorClass.SCHEMA_INVALID,
                error_code=ErrorCode.SCHEMA_VALIDATION_FAILED.value,
                message=message,
                http_status=status,
                fallback_eligible=False,
            )
        if any(
            token in lowered
            for token in (
                "rate limit",
                "too many requests",
                "timeout",
                "timed out",
                "transport failure",
                "connection",
                "upstream error",
                "temporarily unavailable",
            )
        ):
            return ProviderErrorInfo(
                error_class=AiErrorClass.RETRYABLE,
                error_code=ErrorCode.AI_RETRYABLE_ERROR.value,
                message=message,
                http_status=status,
                retry_after_seconds=retry_after_val,
                fallback_eligible=True,
            )
        return ProviderErrorInfo(
            error_class=AiErrorClass.FATAL,
            error_code=exc.code.value,
            message=message,
            http_status=status,
            fallback_eligible=False,
        )

    return ProviderErrorInfo(
        error_class=AiErrorClass.FATAL,
        error_code=ErrorCode.INTERNAL_ERROR.value,
        message=message,
        http_status=status,
        fallback_eligible=False,
    )


# --- Circuit Breaker ---


@dataclass
class _CircuitState:
    state: Literal["closed", "open", "half_open"] = "closed"
    consecutive_failures: int = 0
    opened_at: float | None = None
    half_open_probe_in_flight: bool = False


class ProviderCircuitBreaker:
    """Per-provider circuit breaker with failure threshold, cooldown, and half-open recovery."""

    def __init__(
        self,
        *,
        failure_threshold: int = 3,
        cooldown_seconds: float = 30.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if failure_threshold < 1:
            raise ValueError("failure_threshold must be at least 1")
        if cooldown_seconds <= 0:
            raise ValueError("cooldown_seconds must be positive")
        self._failure_threshold = failure_threshold
        self._cooldown_seconds = float(cooldown_seconds)
        self._clock = clock
        self._states: dict[str, _CircuitState] = {}

    def _entry(self, provider: str) -> _CircuitState:
        return self._states.setdefault(provider, _CircuitState())

    def state(self, provider: str) -> Literal["closed", "open", "half_open"]:
        """Return effective circuit state, accounting for cooldown expiration."""
        entry = self._entry(provider)
        if entry.state == "open" and entry.opened_at is not None:
            if (self._clock() - entry.opened_at) >= self._cooldown_seconds:
                return "half_open"
        return entry.state

    def consecutive_failures(self, provider: str) -> int:
        return self._entry(provider).consecutive_failures

    def allow_request(self, provider: str) -> bool:
        """Return True if a request is permitted through the circuit."""
        entry = self._entry(provider)
        if entry.state == "closed":
            return True
        if entry.state == "open":
            if (
                entry.opened_at is not None
                and (self._clock() - entry.opened_at) >= self._cooldown_seconds
            ):
                entry.state = "half_open"
                entry.half_open_probe_in_flight = True
                return True
            return False
        # half_open: allow only a single probe request at a time
        if not entry.half_open_probe_in_flight:
            entry.half_open_probe_in_flight = True
            return True
        return False

    def record_success(self, provider: str) -> None:
        """Close the circuit and reset consecutive failure count after a successful call."""
        entry = self._entry(provider)
        entry.state = "closed"
        entry.consecutive_failures = 0
        entry.opened_at = None
        entry.half_open_probe_in_flight = False

    def record_failure(self, provider: str) -> None:
        """Record a retryable failure; trip open at threshold or re-open on failed probe."""
        entry = self._entry(provider)
        entry.consecutive_failures += 1
        if entry.state == "half_open":
            entry.state = "open"
            entry.opened_at = self._clock()
            entry.half_open_probe_in_flight = False
            return
        if entry.consecutive_failures >= self._failure_threshold:
            entry.state = "open"
            entry.opened_at = self._clock()
            entry.half_open_probe_in_flight = False

    def reset(self, provider: str) -> None:
        """Administratively reset a provider's circuit breaker to closed."""
        self._states[provider] = _CircuitState()


# --- Resilient Multi-Provider Router ---


def _compute_backoff_seconds(
    attempt_index: int,
    *,
    retry_after: float | None,
    base_seconds: float,
    max_seconds: float,
    jitter_fn: Callable[[float, float], float],
) -> float:
    if retry_after is not None:
        return min(max(0.0, retry_after), max_seconds)
    raw = float(min(base_seconds * (2**attempt_index), max_seconds))
    jitter = float(max(0.0, jitter_fn(0.0, min(0.15, raw * 0.25))))
    return float(min(raw + jitter, max_seconds))


class ProviderRouter:
    """Resilient multi-provider router with policy enforcement, circuit breaker, and ledger."""

    def __init__(
        self,
        *,
        adapters: Mapping[str, ProviderAdapter] | None = None,
        catalog: ProviderCatalog | None = None,
        circuit_breaker: ProviderCircuitBreaker | None = None,
        kill_switches: Mapping[str, bool] | None = None,
        budget_check_fn: Callable[[ProviderRequest, str], None] | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        jitter_fn: Callable[[float, float], float] | None = None,
        base_backoff_seconds: float = 0.25,
        max_backoff_seconds: float = 4.0,
    ) -> None:
        self._adapters: dict[str, ProviderAdapter] = {}
        self._catalog = catalog or ProviderCatalog()
        self._circuit_breaker = circuit_breaker or ProviderCircuitBreaker()
        self._kill_switches: dict[str, bool] = {
            k: bool(v) for k, v in (kill_switches or {}).items()
        }
        self._budget_check_fn = budget_check_fn
        self._sleep_fn = sleep_fn
        self._jitter_fn: Callable[[float, float], float] = (
            jitter_fn if jitter_fn is not None else lambda lo, hi: random.uniform(lo, hi)  # noqa: S311
        )
        self._base_backoff_seconds = max(0.0, float(base_backoff_seconds))
        self._max_backoff_seconds = max(self._base_backoff_seconds, float(max_backoff_seconds))
        self._last_attempts: list[AiProviderAttemptRecord] = []

        if adapters:
            for name, adapter in adapters.items():
                self.register_adapter(adapter, alias=name)

    @property
    def catalog(self) -> ProviderCatalog:
        return self._catalog

    @property
    def circuit_breaker(self) -> ProviderCircuitBreaker:
        return self._circuit_breaker

    @property
    def last_attempts(self) -> list[AiProviderAttemptRecord]:
        """Return a copy of the attempt ledger from the most recent invoke() call."""
        return list(self._last_attempts)

    def register_adapter(
        self,
        adapter: ProviderAdapter,
        *,
        alias: str | None = None,
        capabilities: Iterable[ProviderCapabilities] | None = None,
        killed: bool | None = None,
    ) -> None:
        """Register a ProviderAdapter, its catalog specs, and optional kill-switch state."""
        name = (alias or adapter.provider_name).strip()
        if not name:
            raise ValueError("Provider name must not be empty")
        self._adapters[name] = adapter
        if killed is not None:
            self._kill_switches[name] = bool(killed)
        if capabilities is not None:
            for spec in capabilities:
                self._catalog.register(spec)
        elif isinstance(adapter, MuseProviderAdapter):
            for spec in adapter.catalog_entries():
                if spec.provider != name:
                    spec = spec.model_copy(update={"provider": name})
                self._catalog.register(spec)

    def set_kill_switch(self, provider: str, enabled: bool) -> None:
        """Enable or disable a per-provider emergency kill switch."""
        self._kill_switches[provider] = bool(enabled)
        if enabled:
            self._catalog.record_failure(
                provider,
                error_code=ErrorCode.PROVIDER_DISABLED.value,
                disabled=True,
            )

    def is_killed(self, provider: str) -> bool:
        return self._kill_switches.get(provider, False)

    def get_adapter(self, provider: str) -> ProviderAdapter:
        adapter = self._adapters.get(provider)
        if adapter is None:
            raise NotFoundError(f"Provider adapter '{provider}' is not registered")
        return adapter

    def invoke(
        self,
        request: ProviderRequest,
        *,
        attempt_sink: list[AiProviderAttemptRecord] | None = None,
    ) -> tuple[ProviderResult, list[AiProviderAttemptRecord]]:
        """Route a ProviderRequest with policy enforcement, retries, circuit breaker, and ledger."""
        policy = request.policy
        allowed_set = set(policy.allowed_providers)
        denied_models = set(policy.denied_models)

        if policy.primary_provider not in allowed_set:
            raise FatalRuntimeError(
                f"Primary provider '{policy.primary_provider}' is not permitted by policy",
                code=ErrorCode.NO_ELIGIBLE_PROVIDER,
                details={
                    "primary_provider": policy.primary_provider,
                    "allowed_providers": list(policy.allowed_providers),
                },
            )

        if policy.primary_model and policy.primary_model in denied_models:
            raise FatalRuntimeError(
                f"Requested model '{policy.primary_model}' is denied by provider policy",
                code=ErrorCode.BAD_REQUEST,
                details={"denied_model": policy.primary_model},
            )

        forbid_fallback = (
            request.is_approved_external_action and not policy.allow_fallback_on_approved_action
        )

        # Build ordered deduplicated candidate provider list
        candidates: list[str] = [policy.primary_provider]
        for fallback in policy.fallback_providers:
            if fallback not in candidates and fallback in allowed_set:
                candidates.append(fallback)

        request_sha256 = compute_sha256(
            {
                "capability": request.capability,
                "system_policy": request.system_policy,
                "user_prompt": request.user_prompt,
                "output_schema_id": request.output_schema_id,
                "prompt_version": request.prompt_version,
                "temperature": request.temperature,
                "metadata": request.metadata,
            }
        )
        turn_id = request.trace.turn_id or uuid4()

        attempts: list[AiProviderAttemptRecord] = []
        self._last_attempts = []

        def _record_attempt(record: AiProviderAttemptRecord) -> None:
            attempts.append(record)
            self._last_attempts.append(record)
            if attempt_sink is not None:
                attempt_sink.append(record)

        attempt_number = 0
        last_error_info: ProviderErrorInfo | None = None

        for provider_idx, provider_name in enumerate(candidates):
            if provider_idx > 0 and forbid_fallback:
                raise FatalRuntimeError(
                    "Silent fallback to another provider is prohibited for approved external "
                    "actions",
                    code=ErrorCode.PROVIDER_DISABLED,
                    details={
                        "primary_provider": policy.primary_provider,
                        "blocked_fallback": provider_name,
                        "is_approved_external_action": True,
                    },
                )

            resolved_spec = self._catalog.resolve_model(
                provider_name,
                request.capability,
                preferred_model=policy.primary_model if provider_idx == 0 else None,
                denied_models=denied_models,
            )
            if (
                denied_models
                and resolved_spec is None
                and self._catalog.has_capability_for_provider(provider_name, request.capability)
            ):
                attempt_number += 1
                now = datetime.now(UTC)
                _record_attempt(
                    AiProviderAttemptRecord(
                        workspace_id=request.trace.workspace_id,
                        session_id=request.trace.session_id,
                        turn_id=turn_id,
                        provider=provider_name,
                        model=policy.primary_model or "denied",
                        capability=request.capability,
                        attempt_number=attempt_number,
                        status=AiProviderAttemptStatus.FATAL_FAILURE,
                        request_sha256=request_sha256,
                        latency_ms=0,
                        error_code=ErrorCode.BAD_REQUEST.value,
                        created_at=now,
                        completed_at=now,
                    )
                )
                raise FatalRuntimeError(
                    f"All models for provider '{provider_name}' supporting '{request.capability}' "
                    "are denied by provider policy",
                    code=ErrorCode.BAD_REQUEST,
                    details={"provider": provider_name, "denied_models": sorted(denied_models)},
                )

            model_label = (
                resolved_spec.model_id
                if resolved_spec is not None
                else (policy.primary_model or "unknown")
            )

            adapter = self._adapters.get(provider_name)
            if adapter is None:
                attempt_number += 1
                now = datetime.now(UTC)
                last_error_info = ProviderErrorInfo(
                    error_class=AiErrorClass.PROVIDER_DISABLED,
                    error_code=ErrorCode.PROVIDER_DISABLED.value,
                    message=f"Provider adapter '{provider_name}' is not registered",
                    fallback_eligible=True,
                )
                _record_attempt(
                    AiProviderAttemptRecord(
                        workspace_id=request.trace.workspace_id,
                        session_id=request.trace.session_id,
                        turn_id=turn_id,
                        provider=provider_name,
                        model=model_label,
                        capability=request.capability,
                        attempt_number=attempt_number,
                        status=AiProviderAttemptStatus.FATAL_FAILURE,
                        request_sha256=request_sha256,
                        latency_ms=0,
                        error_code=ErrorCode.PROVIDER_DISABLED.value,
                        created_at=now,
                        completed_at=now,
                    )
                )
                if forbid_fallback:
                    raise ProviderDisabledError(
                        f"Primary provider '{provider_name}' is not registered and fallback is "
                        "prohibited for approved external actions",
                        details={"provider": provider_name, "is_approved_external_action": True},
                    )
                continue

            if self.is_killed(provider_name):
                attempt_number += 1
                now = datetime.now(UTC)
                self._catalog.record_failure(
                    provider_name,
                    error_code=ErrorCode.PROVIDER_DISABLED.value,
                    disabled=True,
                )
                last_error_info = ProviderErrorInfo(
                    error_class=AiErrorClass.PROVIDER_DISABLED,
                    error_code=ErrorCode.PROVIDER_DISABLED.value,
                    message=f"Provider '{provider_name}' is disabled by kill switch",
                    fallback_eligible=True,
                )
                _record_attempt(
                    AiProviderAttemptRecord(
                        workspace_id=request.trace.workspace_id,
                        session_id=request.trace.session_id,
                        turn_id=turn_id,
                        provider=provider_name,
                        model=model_label,
                        capability=request.capability,
                        attempt_number=attempt_number,
                        status=AiProviderAttemptStatus.FATAL_FAILURE,
                        request_sha256=request_sha256,
                        latency_ms=0,
                        error_code=ErrorCode.PROVIDER_DISABLED.value,
                        created_at=now,
                        completed_at=now,
                    )
                )
                if forbid_fallback:
                    raise ProviderDisabledError(
                        f"Primary provider '{provider_name}' is disabled by kill switch and "
                        "fallback is prohibited for approved external actions",
                        details={"provider": provider_name, "is_approved_external_action": True},
                    )
                continue

            if not self._circuit_breaker.allow_request(provider_name):
                attempt_number += 1
                now = datetime.now(UTC)
                self._catalog.record_failure(
                    provider_name,
                    error_code=ErrorCode.SERVICE_UNAVAILABLE.value,
                    circuit_open=True,
                )
                last_error_info = ProviderErrorInfo(
                    error_class=AiErrorClass.RETRYABLE,
                    error_code=ErrorCode.SERVICE_UNAVAILABLE.value,
                    message=f"Circuit breaker is open for provider '{provider_name}'",
                    fallback_eligible=True,
                )
                _record_attempt(
                    AiProviderAttemptRecord(
                        workspace_id=request.trace.workspace_id,
                        session_id=request.trace.session_id,
                        turn_id=turn_id,
                        provider=provider_name,
                        model=model_label,
                        capability=request.capability,
                        attempt_number=attempt_number,
                        status=AiProviderAttemptStatus.RETRYABLE_FAILURE,
                        request_sha256=request_sha256,
                        latency_ms=0,
                        error_code=ErrorCode.SERVICE_UNAVAILABLE.value,
                        created_at=now,
                        completed_at=now,
                    )
                )
                if forbid_fallback:
                    raise ProviderDisabledError(
                        f"Primary provider '{provider_name}' circuit is open and fallback is "
                        "prohibited for approved external actions",
                        details={"provider": provider_name, "is_approved_external_action": True},
                    )
                continue

            if self._budget_check_fn is not None:
                try:
                    self._budget_check_fn(request, provider_name)
                except BudgetExceededError:
                    attempt_number += 1
                    now = datetime.now(UTC)
                    _record_attempt(
                        AiProviderAttemptRecord(
                            workspace_id=request.trace.workspace_id,
                            session_id=request.trace.session_id,
                            turn_id=turn_id,
                            provider=provider_name,
                            model=model_label,
                            capability=request.capability,
                            attempt_number=attempt_number,
                            status=AiProviderAttemptStatus.FATAL_FAILURE,
                            request_sha256=request_sha256,
                            latency_ms=0,
                            error_code=ErrorCode.BUDGET_EXCEEDED.value,
                            created_at=now,
                            completed_at=now,
                        )
                    )
                    raise

            for provider_attempt in range(policy.max_attempts):
                if provider_attempt > 0 and not self._circuit_breaker.allow_request(provider_name):
                    break

                attempt_number += 1
                started_at = datetime.now(UTC)
                t0 = time.monotonic()
                try:
                    result = adapter.send_turn(request)
                except Exception as exc:
                    latency_ms = max(0, int((time.monotonic() - t0) * 1000))
                    err_info = classify_provider_error(exc)
                    last_error_info = err_info

                    if err_info.error_class == AiErrorClass.RETRYABLE:
                        attempt_status = AiProviderAttemptStatus.RETRYABLE_FAILURE
                    elif err_info.error_class == AiErrorClass.CANCELLED:
                        attempt_status = AiProviderAttemptStatus.CANCELLED
                    else:
                        attempt_status = AiProviderAttemptStatus.FATAL_FAILURE

                    _record_attempt(
                        AiProviderAttemptRecord(
                            workspace_id=request.trace.workspace_id,
                            session_id=request.trace.session_id,
                            turn_id=turn_id,
                            provider=provider_name,
                            model=model_label,
                            capability=request.capability,
                            attempt_number=attempt_number,
                            status=attempt_status,
                            request_sha256=request_sha256,
                            latency_ms=latency_ms,
                            error_code=err_info.error_code,
                            created_at=started_at,
                            completed_at=datetime.now(UTC),
                        )
                    )

                    if err_info.error_class == AiErrorClass.RETRYABLE:
                        self._circuit_breaker.record_failure(provider_name)
                        circuit_is_open = self._circuit_breaker.state(provider_name) == "open"
                        self._catalog.record_failure(
                            provider_name,
                            error_code=err_info.error_code,
                            circuit_open=circuit_is_open,
                        )
                        if circuit_is_open:
                            break
                        if provider_attempt + 1 < policy.max_attempts:
                            delay = _compute_backoff_seconds(
                                provider_attempt,
                                retry_after=err_info.retry_after_seconds,
                                base_seconds=self._base_backoff_seconds,
                                max_seconds=self._max_backoff_seconds,
                                jitter_fn=self._jitter_fn,
                            )
                            self._sleep_fn(delay)
                            continue
                        break

                    if err_info.error_class == AiErrorClass.PROVIDER_DISABLED:
                        self._catalog.record_failure(
                            provider_name,
                            error_code=err_info.error_code,
                            disabled=True,
                        )
                        break

                    self._catalog.record_failure(
                        provider_name,
                        error_code=err_info.error_code,
                    )
                    if err_info.error_class == AiErrorClass.CANCELLED:
                        raise (
                            exc
                            if isinstance(exc, CancelledRuntimeError)
                            else CancelledRuntimeError(err_info.message)
                        ) from exc
                    if err_info.error_class == AiErrorClass.APPROVAL_REQUIRED:
                        raise (
                            exc
                            if isinstance(exc, ApprovalRequiredError)
                            else ApprovalRequiredError(err_info.message)
                        ) from exc
                    if err_info.error_class == AiErrorClass.SCHEMA_INVALID:
                        raise (
                            exc
                            if isinstance(exc, SchemaInvalidRuntimeError)
                            else SchemaInvalidRuntimeError(err_info.message)
                        ) from exc
                    if isinstance(exc, MetuseError):
                        raise
                    raise FatalRuntimeError(
                        err_info.message,
                        details={"provider": provider_name, "error_code": err_info.error_code},
                    ) from exc

                measured_ms = max(0, int((time.monotonic() - t0) * 1000))
                latency_ms = result.latency_ms if result.latency_ms > 0 else measured_ms

                if result.model in denied_models:
                    _record_attempt(
                        AiProviderAttemptRecord(
                            workspace_id=request.trace.workspace_id,
                            session_id=request.trace.session_id,
                            turn_id=turn_id,
                            provider=provider_name,
                            model=result.model,
                            capability=request.capability,
                            attempt_number=attempt_number,
                            status=AiProviderAttemptStatus.FATAL_FAILURE,
                            request_sha256=request_sha256,
                            latency_ms=latency_ms,
                            error_code=ErrorCode.BAD_REQUEST.value,
                            created_at=started_at,
                            completed_at=datetime.now(UTC),
                        )
                    )
                    raise FatalRuntimeError(
                        f"Provider '{provider_name}' executed denied model '{result.model}'",
                        code=ErrorCode.BAD_REQUEST,
                        details={"provider": provider_name, "denied_model": result.model},
                    )

                self._circuit_breaker.record_success(provider_name)
                self._catalog.record_success(provider_name, latency_ms=latency_ms)
                _record_attempt(
                    AiProviderAttemptRecord(
                        workspace_id=request.trace.workspace_id,
                        session_id=request.trace.session_id,
                        turn_id=turn_id,
                        provider=provider_name,
                        model=result.model,
                        capability=request.capability,
                        attempt_number=attempt_number,
                        status=AiProviderAttemptStatus.SUCCEEDED,
                        request_sha256=request_sha256,
                        usage={
                            "input_units": result.input_units,
                            "output_units": result.output_units,
                            "estimated_cost_usd": str(result.estimated_cost_usd),
                        },
                        latency_ms=latency_ms,
                        created_at=started_at,
                        completed_at=datetime.now(UTC),
                    )
                )
                return result, attempts

            if forbid_fallback:
                if (
                    last_error_info is not None
                    and last_error_info.error_class == AiErrorClass.PROVIDER_DISABLED
                ):
                    raise ProviderDisabledError(
                        f"Primary provider '{provider_name}' is unavailable and fallback is "
                        "prohibited for approved external actions",
                        details={
                            "provider": provider_name,
                            "is_approved_external_action": True,
                            "last_error": last_error_info.message,
                        },
                    )
                raise FatalRuntimeError(
                    f"Primary provider '{provider_name}' failed and silent fallback is "
                    "prohibited for approved external actions",
                    code=ErrorCode.PROVIDER_DISABLED,
                    details={
                        "provider": provider_name,
                        "is_approved_external_action": True,
                        "last_error": last_error_info.message if last_error_info else None,
                    },
                )

        if last_error_info is not None:
            if last_error_info.error_class == AiErrorClass.PROVIDER_DISABLED:
                raise ProviderDisabledError(
                    f"All eligible providers are disabled: {last_error_info.message}",
                    details={"attempt_count": len(attempts)},
                )
            if last_error_info.error_class == AiErrorClass.RETRYABLE:
                raise RetryableRuntimeError(
                    f"All eligible providers failed with retryable errors: "
                    f"{last_error_info.message}",
                    details={"attempt_count": len(attempts)},
                )

        raise FatalRuntimeError(
            "No eligible AI provider succeeded for request",
            code=ErrorCode.NO_ELIGIBLE_PROVIDER,
            details={"attempt_count": len(attempts)},
        )
