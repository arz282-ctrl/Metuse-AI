"""Allowlisted, schema-validated tool registry with idempotency, timeouts, and secret scrubbing."""

from __future__ import annotations

import hmac
import json
import re
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from packages.ai_runtime.contracts import (
    AiApprovalRecord,
    AiToolCallRecord,
    ApprovalRequirement,
    ToolDecision,
    ToolInvocation,
    ToolManifest,
    compute_sha256,
)
from packages.shared.enums import (
    AiApprovalStatus,
    AiApprovalType,
    AiToolCallStatus,
    AiToolScope,
    ErrorCode,
)
from packages.shared.errors import (
    ApprovalRequiredError,
    ConflictError,
    PermissionDeniedError,
    RetryableRuntimeError,
    SchemaInvalidRuntimeError,
    ValidationDomainError,
)
from packages.shared.scrubbing import scrub_secrets

# Strict denylist preventing arbitrary shell, unrestricted filesystem, or raw browser automation.
PROHIBITED_TOOL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(?i)(?<![a-z0-9])(shell|bash|zsh|sh|cmd|powershell|subprocess|popen|exec|eval|"
        r"os_exec|run_command|terminal)(?![a-z0-9])"
    ),
    re.compile(
        r"(?i)(unrestricted[._\-\s]?(fs|filesystem|file|browser)|"
        r"arbitrary[._\-\s]?(shell|file|filesystem|browser|code)|"
        r"raw[._\-\s]?(fs|filesystem|browser|shell)|"
        r"(?<![a-z0-9])(playwright|puppeteer|selenium|rm_rf|fs_write_any)(?![a-z0-9]))"
    ),
)

_ALLOWED_STATES = frozenset({"approved", "internal"})


def _is_prohibited_tool(manifest: ToolManifest) -> str | None:
    """Return the offending pattern description if manifest matches any prohibited capability."""
    for target in (manifest.tool_name, manifest.description):
        for pattern in PROHIBITED_TOOL_PATTERNS:
            match = pattern.search(target)
            if match is not None:
                return match.group(0)
    return None


def compute_tool_subject_sha256(
    *,
    tool_name: str,
    tool_version: str,
    workspace_id: UUID,
    client_id: UUID | None,
    arguments: dict[str, Any],
) -> str:
    """Compute exact canonical SHA-256 subject hash bound to tool identity, scope, and args."""
    return compute_sha256(
        {
            "tool_name": tool_name,
            "tool_version": tool_version,
            "workspace_id": str(workspace_id),
            "client_id": str(client_id) if client_id is not None else None,
            "arguments": arguments,
        }
    )


def _validate_json_schema_basic(arguments: dict[str, Any], schema: dict[str, Any]) -> list[str]:
    """Perform lightweight deterministic JSON Schema checks when no Pydantic model is attached."""
    errors: list[str] = []
    if not schema:
        return errors

    required_fields = schema.get("required")
    if isinstance(required_fields, list):
        for key in required_fields:
            if isinstance(key, str) and key not in arguments:
                errors.append(f"Missing required argument '{key}'")

    properties = schema.get("properties")
    if isinstance(properties, dict):
        if schema.get("additionalProperties") is False:
            extra_keys = sorted(set(arguments.keys()) - set(properties.keys()))
            if extra_keys:
                errors.append(f"Unexpected arguments: {', '.join(extra_keys)}")

        type_map: dict[str, tuple[type[Any], ...]] = {
            "string": (str,),
            "integer": (int,),
            "number": (int, float),
            "boolean": (bool,),
            "array": (list,),
            "object": (dict,),
        }
        for key, prop_spec in properties.items():
            if key not in arguments or not isinstance(prop_spec, dict):
                continue
            expected_type = prop_spec.get("type")
            val = arguments[key]
            if isinstance(expected_type, str) and expected_type in type_map:
                if expected_type == "integer" and isinstance(val, bool):
                    errors.append(f"Argument '{key}' must be an integer")
                elif expected_type == "number" and isinstance(val, bool):
                    errors.append(f"Argument '{key}' must be a number")
                elif not isinstance(val, type_map[expected_type]):
                    errors.append(f"Argument '{key}' must be of type '{expected_type}'")

    return errors


def _truncate_output_if_needed(payload: dict[str, Any], max_output_bytes: int) -> dict[str, Any]:
    """Guarantee UTF-8 JSON representation of tool output fits within max_output_bytes."""
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode(
        "utf-8"
    )
    if len(encoded) <= max_output_bytes:
        return payload

    envelope_overhead = 160
    preview_budget = max(32, max_output_bytes - envelope_overhead)
    preview_text = encoded[:preview_budget].decode("utf-8", errors="ignore")
    truncated: dict[str, Any] = {
        "truncated": True,
        "original_bytes": len(encoded),
        "max_output_bytes": max_output_bytes,
        "preview": preview_text,
    }
    while (
        len(json.dumps(truncated, separators=(",", ":")).encode("utf-8")) > max_output_bytes
        and len(preview_text) > 16
    ):
        preview_text = preview_text[: len(preview_text) // 2]
        truncated["preview"] = preview_text
    return truncated


@dataclass(frozen=True)
class RegisteredTool:
    """Registered allowlisted tool manifest, handler, and optional Pydantic validators."""

    manifest: ToolManifest
    handler: Callable[[ToolInvocation], dict[str, Any]]
    input_model: type[BaseModel] | None = None
    output_model: type[BaseModel] | None = None


class ToolRegistry:
    """Allowlisted runtime tool registry enforcing scopes, schemas, approvals, and idempotency."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._tools: dict[str, RegisteredTool] = {}
        self._idempotency_cache: dict[tuple[UUID, str], AiToolCallRecord] = {}
        self._inflight_locks: dict[tuple[UUID, str], threading.Lock] = {}

    def register(
        self,
        manifest: ToolManifest,
        handler: Callable[[ToolInvocation], dict[str, Any]],
        input_model: type[BaseModel] | None = None,
        output_model: type[BaseModel] | None = None,
    ) -> None:
        """Register an allowlisted tool; reject arbitrary shell, filesystem, or browser patterns."""
        prohibited = _is_prohibited_tool(manifest)
        if prohibited is not None:
            raise ValidationDomainError(
                f"Tool '{manifest.tool_name}' matches prohibited capability '{prohibited}'",
                code=ErrorCode.AI_TOOL_NOT_ALLOWED,
                details={"tool_name": manifest.tool_name, "matched": prohibited},
            )
        with self._lock:
            self._tools[manifest.tool_name] = RegisteredTool(
                manifest=manifest,
                handler=handler,
                input_model=input_model,
                output_model=output_model,
            )

    def get_manifest(self, tool_name: str) -> ToolManifest | None:
        with self._lock:
            entry = self._tools.get(tool_name)
            return entry.manifest if entry is not None else None

    def list_manifests(self) -> list[ToolManifest]:
        with self._lock:
            return [self._tools[name].manifest for name in sorted(self._tools)]

    def get_cached_call(self, workspace_id: UUID, idempotency_key: str) -> AiToolCallRecord | None:
        """Return a previously completed tool call for (workspace_id, idempotency_key)."""
        with self._lock:
            return self._idempotency_cache.get((workspace_id, idempotency_key))

    def evaluate_policy(self, invocation: ToolInvocation) -> ToolDecision:
        """Evaluate allowlist state, scope authorization, input schema, and approval requirement."""
        with self._lock:
            registered = self._tools.get(invocation.tool_name)

        if registered is None:
            return ToolDecision(
                allowed=False,
                requires_approval=False,
                reason=f"Tool '{invocation.tool_name}' is not registered in allowlist",
            )

        manifest = registered.manifest
        if manifest.allowlist_state not in _ALLOWED_STATES:
            return ToolDecision(
                allowed=False,
                requires_approval=False,
                reason=(
                    f"Tool '{manifest.tool_name}' is not executable in state "
                    f"'{manifest.allowlist_state}'"
                ),
            )

        required_set = set(manifest.required_scopes)
        granted_set = set(invocation.granted_scopes)
        missing_scopes = sorted(scope.value for scope in (required_set - granted_set))
        if missing_scopes:
            return ToolDecision(
                allowed=False,
                requires_approval=False,
                reason=f"Missing required tool scopes: {', '.join(missing_scopes)}",
            )

        canonical_args: dict[str, Any] = dict(invocation.arguments)
        if registered.input_model is not None:
            try:
                validated = registered.input_model.model_validate(invocation.arguments)
                canonical_args = validated.model_dump(mode="json")
            except ValidationError as exc:
                return ToolDecision(
                    allowed=False,
                    requires_approval=False,
                    reason=f"Input schema validation failed: {exc.error_count()} error(s)",
                )
        elif manifest.input_json_schema:
            schema_errors = _validate_json_schema_basic(
                invocation.arguments, manifest.input_json_schema
            )
            if schema_errors:
                return ToolDecision(
                    allowed=False,
                    requires_approval=False,
                    reason="; ".join(schema_errors),
                )

        subject_sha256 = compute_tool_subject_sha256(
            tool_name=manifest.tool_name,
            tool_version=manifest.tool_version,
            workspace_id=invocation.workspace_id,
            client_id=invocation.client_id,
            arguments=canonical_args,
        )

        if manifest.approval.required:
            return ToolDecision(
                allowed=True,
                requires_approval=True,
                reason=f"Tool '{manifest.tool_name}' requires explicit human approval",
                subject_sha256=subject_sha256,
                approval_requirement=manifest.approval,
            )

        return ToolDecision(
            allowed=True,
            requires_approval=False,
            reason="Allowed",
            subject_sha256=subject_sha256,
            approval_requirement=None,
        )

    def execute(
        self,
        invocation: ToolInvocation,
        *,
        approval: AiApprovalRecord | None = None,
        now: datetime | None = None,
    ) -> AiToolCallRecord:
        """Execute an allowlisted tool with idempotency, approval, timeout, and output bounds."""
        with self._lock:
            registered = self._tools.get(invocation.tool_name)

        if registered is None:
            raise PermissionDeniedError(
                f"Tool '{invocation.tool_name}' is not registered in allowlist",
                code=ErrorCode.AI_TOOL_NOT_ALLOWED,
                details={"tool_name": invocation.tool_name},
            )

        manifest = registered.manifest
        if manifest.allowlist_state not in _ALLOWED_STATES:
            raise PermissionDeniedError(
                f"Tool '{manifest.tool_name}' is disabled or revoked "
                f"(state='{manifest.allowlist_state}')",
                code=ErrorCode.AI_TOOL_NOT_ALLOWED,
                details={
                    "tool_name": manifest.tool_name,
                    "allowlist_state": manifest.allowlist_state,
                },
            )

        required_set = set(manifest.required_scopes)
        granted_set = set(invocation.granted_scopes)
        missing_scopes = sorted(scope.value for scope in (required_set - granted_set))
        if missing_scopes:
            raise PermissionDeniedError(
                f"Missing required tool scopes: {', '.join(missing_scopes)}",
                code=ErrorCode.AI_TOOL_SCOPE_DENIED,
                details={"missing_scopes": missing_scopes},
            )

        canonical_args: dict[str, Any] = dict(invocation.arguments)
        if registered.input_model is not None:
            try:
                validated = registered.input_model.model_validate(invocation.arguments)
                canonical_args = validated.model_dump(mode="json")
            except ValidationError as exc:
                raise SchemaInvalidRuntimeError(
                    f"Tool '{manifest.tool_name}' input failed schema validation",
                    code=ErrorCode.SCHEMA_VALIDATION_FAILED,
                    details={"tool_name": manifest.tool_name, "errors": exc.errors()},
                ) from exc
        elif manifest.input_json_schema:
            schema_errors = _validate_json_schema_basic(
                invocation.arguments, manifest.input_json_schema
            )
            if schema_errors:
                raise SchemaInvalidRuntimeError(
                    f"Tool '{manifest.tool_name}' input failed JSON Schema validation",
                    code=ErrorCode.SCHEMA_VALIDATION_FAILED,
                    details={"tool_name": manifest.tool_name, "errors": schema_errors},
                )

        input_sha256 = compute_sha256(canonical_args)
        subject_sha256 = compute_tool_subject_sha256(
            tool_name=manifest.tool_name,
            tool_version=manifest.tool_version,
            workspace_id=invocation.workspace_id,
            client_id=invocation.client_id,
            arguments=canonical_args,
        )

        cache_key = (invocation.workspace_id, invocation.idempotency_key)
        with self._lock:
            key_lock = self._inflight_locks.setdefault(cache_key, threading.Lock())

        with key_lock:
            with self._lock:
                existing = self._idempotency_cache.get(cache_key)
            if existing is not None:
                if (
                    existing.tool_name == manifest.tool_name
                    and existing.input_sha256 == input_sha256
                ):
                    return existing
                raise ConflictError(
                    f"Idempotency key '{invocation.idempotency_key}' was already used with "
                    "different tool or input arguments",
                    code=ErrorCode.IDEMPOTENCY_CONFLICT,
                    details={
                        "idempotency_key": invocation.idempotency_key,
                        "existing_tool_name": existing.tool_name,
                        "requested_tool_name": manifest.tool_name,
                    },
                )

            current_time = now or datetime.now(UTC)
            if manifest.approval.required:
                if approval is None:
                    raise ApprovalRequiredError(
                        f"Tool '{manifest.tool_name}' requires exact-hash human approval",
                        code=ErrorCode.AI_APPROVAL_REQUIRED,
                        details={
                            "tool_name": manifest.tool_name,
                            "subject_sha256": subject_sha256,
                        },
                    )
                if approval.workspace_id != invocation.workspace_id:
                    raise PermissionDeniedError(
                        "Approval workspace does not match tool invocation workspace",
                        code=ErrorCode.WORKSPACE_ACCESS_DENIED,
                    )
                if approval.status != AiApprovalStatus.APPROVED:
                    raise ApprovalRequiredError(
                        f"Approval '{approval.id}' is not approved "
                        f"(status='{approval.status.value}')",
                        code=ErrorCode.AI_APPROVAL_REQUIRED,
                        details={"approval_id": str(approval.id), "status": approval.status.value},
                    )
                if current_time >= approval.expires_at:
                    raise ConflictError(
                        f"Approval '{approval.id}' has expired",
                        code=ErrorCode.AI_APPROVAL_EXPIRED,
                        details={"approval_id": str(approval.id)},
                    )
                if not hmac.compare_digest(approval.subject_sha256, subject_sha256):
                    raise ConflictError(
                        "Approval subject hash does not match current tool invocation",
                        code=ErrorCode.AI_APPROVAL_SUBJECT_MISMATCH,
                        details={
                            "approval_id": str(approval.id),
                            "expected_subject_sha256": approval.subject_sha256,
                            "actual_subject_sha256": subject_sha256,
                        },
                    )

            started_at = current_time
            executor = ThreadPoolExecutor(max_workers=1)
            try:
                future = executor.submit(registered.handler, invocation)
                raw_result = future.result(timeout=manifest.timeout_seconds)
            except FuturesTimeoutError as exc:
                raise RetryableRuntimeError(
                    f"Tool '{manifest.tool_name}' exceeded timeout of {manifest.timeout_seconds}s",
                    code=ErrorCode.AI_RETRYABLE_ERROR,
                    details={
                        "tool_name": manifest.tool_name,
                        "timeout_seconds": manifest.timeout_seconds,
                    },
                ) from exc
            finally:
                executor.shutdown(wait=False, cancel_futures=True)

            if not isinstance(raw_result, dict):
                raise SchemaInvalidRuntimeError(
                    f"Tool '{manifest.tool_name}' returned non-dict output",
                    code=ErrorCode.SCHEMA_VALIDATION_FAILED,
                )

            validated_result: dict[str, Any] = raw_result
            if registered.output_model is not None:
                try:
                    validated_out = registered.output_model.model_validate(raw_result)
                    validated_result = validated_out.model_dump(mode="json")
                except ValidationError as exc:
                    raise SchemaInvalidRuntimeError(
                        f"Tool '{manifest.tool_name}' output failed schema validation",
                        code=ErrorCode.SCHEMA_VALIDATION_FAILED,
                        details={"tool_name": manifest.tool_name, "errors": exc.errors()},
                    ) from exc

            scrubbed_raw = scrub_secrets(validated_result)
            scrubbed_result: dict[str, Any] = scrubbed_raw if isinstance(scrubbed_raw, dict) else {}
            bounded_result = _truncate_output_if_needed(scrubbed_result, manifest.max_output_bytes)
            result_sha256 = compute_sha256(bounded_result)
            completed_at = datetime.now(UTC)

            record = AiToolCallRecord(
                session_id=invocation.session_id,
                turn_id=invocation.turn_id,
                workspace_id=invocation.workspace_id,
                tool_name=manifest.tool_name,
                tool_version=manifest.tool_version,
                requested_scope=[s.value for s in manifest.required_scopes],
                input=canonical_args,
                input_sha256=input_sha256,
                status=AiToolCallStatus.SUCCEEDED,
                approval_id=approval.id if approval is not None else None,
                idempotency_key=invocation.idempotency_key,
                result_preview=bounded_result,
                result_sha256=result_sha256,
                started_at=started_at,
                completed_at=completed_at,
            )

            with self._lock:
                self._idempotency_cache[cache_key] = record
            return record


# --- Typed Default Metuse Allowlisted Tools ---


class ReadBrandInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    brand_profile_id: str | None = None
    brand_name: str = Field(default="Client Brand", min_length=1, max_length=120)


class DraftBriefInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    topic: str = Field(min_length=1, max_length=240)
    target_audience: str = Field(default="growth-focused buyers", min_length=1, max_length=160)
    channel: str = Field(default="instagram_reels", min_length=1, max_length=64)


class SubmitVideoGenInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    prompt: str = Field(min_length=3, max_length=1000)
    aspect_ratio: str = Field(default="9:16")
    duration_seconds: int = Field(default=5, ge=3, le=15)


class PreparePostInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    caption: str = Field(min_length=1, max_length=2200)
    media_asset_id: str = Field(min_length=1, max_length=128)
    channel: str = Field(default="instagram_reels")


class ExecutePostInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content_item_id: str = Field(min_length=1, max_length=128)
    channel: str = Field(default="instagram_reels")
    scheduled_for: str | None = None


class ExecuteAdCampaignInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ad_draft_id: str = Field(min_length=1, max_length=128)
    ad_account_id: str = Field(min_length=1, max_length=128)
    daily_budget_cents: int = Field(ge=100)


def register_default_metuse_tools(registry: ToolRegistry) -> ToolRegistry:
    """Register the standard allowlisted Metuse AI runtime tools on a ToolRegistry."""

    def _read_brand(inv: ToolInvocation) -> dict[str, Any]:
        args = ReadBrandInput.model_validate(inv.arguments)
        return {
            "workspace_id": str(inv.workspace_id),
            "brand_profile_id": args.brand_profile_id or "default",
            "brand_name": args.brand_name,
            "voice": "clear, evidence-backed, conversion-focused",
        }

    def _draft_brief(inv: ToolInvocation) -> dict[str, Any]:
        args = DraftBriefInput.model_validate(inv.arguments)
        return {
            "status": "drafted",
            "topic": args.topic,
            "target_audience": args.target_audience,
            "channel": args.channel,
            "outline": [
                f"Hook for {args.target_audience} on {args.topic}",
                "Evidence-backed value breakdown",
                "Clear conversion CTA",
            ],
        }

    def _submit_video_gen(inv: ToolInvocation) -> dict[str, Any]:
        args = SubmitVideoGenInput.model_validate(inv.arguments)
        return {
            "status": "queued",
            "aspect_ratio": args.aspect_ratio,
            "duration_seconds": args.duration_seconds,
            "prompt_sha256": compute_sha256(args.prompt),
        }

    def _prepare_post(inv: ToolInvocation) -> dict[str, Any]:
        args = PreparePostInput.model_validate(inv.arguments)
        return {
            "status": "prepared",
            "channel": args.channel,
            "media_asset_id": args.media_asset_id,
            "caption_length": len(args.caption),
            "ready_for_approval": True,
        }

    def _execute_post(inv: ToolInvocation) -> dict[str, Any]:
        args = ExecutePostInput.model_validate(inv.arguments)
        return {
            "status": "published",
            "content_item_id": args.content_item_id,
            "channel": args.channel,
            "scheduled_for": args.scheduled_for,
            "idempotency_key": inv.idempotency_key,
        }

    def _execute_campaign(inv: ToolInvocation) -> dict[str, Any]:
        args = ExecuteAdCampaignInput.model_validate(inv.arguments)
        return {
            "status": "executed",
            "ad_draft_id": args.ad_draft_id,
            "ad_account_id": args.ad_account_id,
            "daily_budget_cents": args.daily_budget_cents,
            "idempotency_key": inv.idempotency_key,
        }

    registry.register(
        ToolManifest(
            tool_name="workspace.read_brand",
            tool_version="1.0.0",
            description="Read workspace brand profile summary within tenant boundaries.",
            required_scopes=(AiToolScope.WORKSPACE_READ, AiToolScope.BRAND_READ),
            input_json_schema=ReadBrandInput.model_json_schema(),
        ),
        _read_brand,
        input_model=ReadBrandInput,
    )
    registry.register(
        ToolManifest(
            tool_name="content.draft_brief",
            tool_version="1.0.0",
            description="Draft a structured creative brief without external side effects.",
            required_scopes=(AiToolScope.CONTENT_WRITE,),
            input_json_schema=DraftBriefInput.model_json_schema(),
        ),
        _draft_brief,
        input_model=DraftBriefInput,
    )
    registry.register(
        ToolManifest(
            tool_name="video.submit_generation_request",
            tool_version="1.0.0",
            description="Queue a bounded video generation request via the video gateway.",
            required_scopes=(AiToolScope.VIDEO_GENERATE,),
            input_json_schema=SubmitVideoGenInput.model_json_schema(),
        ),
        _submit_video_gen,
        input_model=SubmitVideoGenInput,
    )
    registry.register(
        ToolManifest(
            tool_name="publish.prepare_post",
            tool_version="1.0.0",
            description="Prepare a social post package for human review before publishing.",
            required_scopes=(AiToolScope.PUBLISH_PREPARE,),
            input_json_schema=PreparePostInput.model_json_schema(),
        ),
        _prepare_post,
        input_model=PreparePostInput,
    )
    registry.register(
        ToolManifest(
            tool_name="publish.execute_post",
            tool_version="1.0.0",
            description="Publish an approved social content item after remote state verification.",
            required_scopes=(AiToolScope.PUBLISH_EXECUTE,),
            input_json_schema=ExecutePostInput.model_json_schema(),
            approval=ApprovalRequirement(
                required=True,
                approval_type=AiApprovalType.PUBLISH,
                required_permission="ai:approve",
                ttl_seconds=3600,
                requires_remote_verification=True,
            ),
        ),
        _execute_post,
        input_model=ExecutePostInput,
    )
    registry.register(
        ToolManifest(
            tool_name="ads.execute_campaign",
            tool_version="1.0.0",
            description="Launch an approved paid ad campaign after remote state verification.",
            required_scopes=(AiToolScope.ADS_EXECUTE,),
            input_json_schema=ExecuteAdCampaignInput.model_json_schema(),
            approval=ApprovalRequirement(
                required=True,
                approval_type=AiApprovalType.SPEND,
                required_permission="ai:approve",
                ttl_seconds=3600,
                requires_remote_verification=True,
            ),
        ),
        _execute_campaign,
        input_model=ExecuteAdCampaignInput,
    )
    return registry
