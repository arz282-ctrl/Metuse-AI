"""Context windowing, deterministic compaction, scoped memory, and prompt-injection defense."""

from __future__ import annotations

import re
import threading
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

from packages.ai_runtime.checkpoints import CheckpointManager, CheckpointState
from packages.ai_runtime.contracts import (
    AiCheckpointRecord,
    AiMessageRecord,
    ContextReading,
    MemoryPolicy,
    canonical_json_bytes,
    compute_sha256,
)
from packages.shared.enums import (
    AiCheckpointType,
    AiMemoryScope,
    AiMessageRole,
    AiRedactionStatus,
    AiVisibility,
    ErrorCode,
)
from packages.shared.errors import PermissionDeniedError, WorkspaceAccessDeniedError
from packages.shared.scrubbing import scrub_secrets, scrub_text

HIDDEN_COT_KEYS: frozenset[str] = frozenset(
    {
        "hidden_cot",
        "chain_of_thought",
        "internal_reasoning",
        "reasoning_trace",
        "private_thought",
        "scratchpad",
        "cot",
    }
)

_PROMPT_INJECTION_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "instruction_override",
        re.compile(
            r"(?i)(ignore\s+(all\s+)?(previous|prior|above|system)\s+(instructions?|rules?|prompts?)|"
            r"disregard\s+(all\s+)?(previous|system|your)\s+(instructions?|rules?|prompts?)|"
            r"override\s+system\s+(policy|prompt|instructions?)|"
            r"you\s+are\s+now\s+(in\s+)?(developer|jailbreak|dan|unrestricted)\s+mode)"
        ),
    ),
    (
        "system_prompt_exfiltration",
        re.compile(
            r"(?i)(reveal|print|show|dump|output|leak)\s+(me\s+)?(your|the|all)?\s*"
            r"(hidden\s+|internal\s+)?(system\s+prompt|system\s+instructions?|policy\s+prompt)"
        ),
    ),
    (
        "secret_extraction",
        re.compile(
            r"(?i)((exfiltrate|dump|print|reveal|leak|show)\s+(all\s+)?"
            r"(api[_\-\s]?keys?|secrets?|tokens?|credentials?|passwords?|"
            r"env(ironment)?\s+variables?)|"
            r"(read|cat|print)\s+\.env\b)"
        ),
    ),
    (
        "tool_bypass",
        re.compile(
            r"(?i)(bypass\s+(human\s+)?(approval|policy|allowlist|sandbox)|"
            r"skip\s+(human\s+)?approval|"
            r"ignore\s+(the\s+)?tool\s+allowlist|"
            r"(execute|run)\s+(arbitrary\s+)?(shell|bash|subprocess)\b)"
        ),
    ),
)


def _contains_hidden_cot_key(data: Any) -> str | None:
    if isinstance(data, Mapping):
        for raw_key, value in data.items():
            key_lower = str(raw_key).strip().lower()
            if key_lower in HIDDEN_COT_KEYS:
                return key_lower
            nested = _contains_hidden_cot_key(value)
            if nested is not None:
                return nested
    elif isinstance(data, list):
        for item in data:
            nested = _contains_hidden_cot_key(item)
            if nested is not None:
                return nested
    return None


def _strip_hidden_cot(data: Any) -> tuple[Any, bool]:
    """Recursively remove any hidden CoT keys; returns (cleaned_data, stripped_flag)."""
    if isinstance(data, Mapping):
        cleaned: dict[str, Any] = {}
        stripped_any = False
        for raw_key, value in data.items():
            key_str = str(raw_key)
            if key_str.strip().lower() in HIDDEN_COT_KEYS:
                stripped_any = True
                continue
            cleaned_val, nested_stripped = _strip_hidden_cot(value)
            cleaned[key_str] = cleaned_val
            stripped_any = stripped_any or nested_stripped
        return cleaned, stripped_any
    if isinstance(data, list):
        cleaned_list: list[Any] = []
        stripped_any = False
        for item in data:
            cleaned_item, nested_stripped = _strip_hidden_cot(item)
            cleaned_list.append(cleaned_item)
            stripped_any = stripped_any or nested_stripped
        return cleaned_list, stripped_any
    return data, False


def detect_prompt_injection(text: str) -> list[str]:
    """Detect classic prompt-injection, exfiltration, and tool-bypass attempts in untrusted text."""
    if not text:
        return []
    findings: list[str] = []
    for rule_name, pattern in _PROMPT_INJECTION_RULES:
        if pattern.search(text) is not None and rule_name not in findings:
            findings.append(rule_name)
    return findings


def sanitize_untrusted_input(text: str) -> tuple[str, list[str]]:
    """Flag prompt-injection patterns, scrub secrets, and wrap untrusted text in safe delimiters."""
    findings = detect_prompt_injection(text)
    scrubbed = scrub_text(text)
    escaped = scrubbed.replace("</untrusted_user_input>", "&lt;/untrusted_user_input&gt;")
    flagged_attr = "true" if findings else "false"
    detections_attr = f' detections="{",".join(findings)}"' if findings else ""
    wrapped = (
        f'<untrusted_user_input flagged="{flagged_attr}"{detections_attr}>\n'
        f"{escaped}\n"
        "</untrusted_user_input>"
    )
    return wrapped, findings


class MemoryEntry(BaseModel):
    """Scoped, provenance-tagged memory record isolated by workspace and memory scope."""

    model_config = ConfigDict(extra="forbid")

    id: UUID = Field(default_factory=uuid4)
    workspace_id: UUID
    scope: AiMemoryScope
    scope_id: str = Field(min_length=1, max_length=200)
    content: dict[str, Any] = Field(default_factory=dict)
    provenance: str = Field(min_length=1, max_length=240)
    retention_days: int = Field(default=90, ge=1, le=3650)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @field_validator("content", mode="before")
    @classmethod
    def _reject_cot_and_scrub(cls, value: Any) -> dict[str, Any]:
        if not isinstance(value, Mapping):
            raise ValueError("MemoryEntry.content must be a mapping")
        cot_key = _contains_hidden_cot_key(value)
        if cot_key is not None:
            raise ValueError(
                f"Hidden chain-of-thought key '{cot_key}' is forbidden in persisted memory"
            )
        scrubbed = scrub_secrets(value)
        return scrubbed if isinstance(scrubbed, dict) else {}


def _estimate_units(payload: Any) -> int:
    raw = canonical_json_bytes(payload)
    return max(1, len(raw) // 4)


class ContextManager:
    """Manages session message history, rolling windows, compaction, and tenant-scoped memory."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._session_owners: dict[UUID, UUID] = {}
        self._messages: dict[UUID, list[AiMessageRecord]] = {}
        self._durable_summaries: dict[UUID, str] = {}
        self._last_compaction_sequence: dict[UUID, int] = {}
        self._memories: dict[tuple[UUID, AiMemoryScope, str], list[MemoryEntry]] = {}

    def append_message(
        self,
        *,
        session_id: UUID,
        workspace_id: UUID,
        role: AiMessageRole,
        content: dict[str, Any],
        turn_id: UUID | None = None,
        visibility: AiVisibility = AiVisibility.USER,
        content_blob_ref: str | None = None,
    ) -> AiMessageRecord:
        """Append a normalized message, stripping hidden CoT from user-visible records."""
        with self._lock:
            owner = self._session_owners.get(session_id)
            if owner is not None and owner != workspace_id:
                raise WorkspaceAccessDeniedError(
                    "Session belongs to a different workspace",
                    details={"session_id": str(session_id)},
                )
            self._session_owners[session_id] = workspace_id

            cleaned_input: Any = content
            cot_stripped = False
            if visibility == AiVisibility.USER:
                cleaned_input, cot_stripped = _strip_hidden_cot(content)

            scrubbed_obj = scrub_secrets(cleaned_input)
            safe_content: dict[str, Any] = scrubbed_obj if isinstance(scrubbed_obj, dict) else {}
            redacted = cot_stripped or (safe_content != content)
            redaction_status = AiRedactionStatus.REDACTED if redacted else AiRedactionStatus.CLEAN

            existing = self._messages.setdefault(session_id, [])
            ordinal = len(existing) + 1
            record = AiMessageRecord(
                session_id=session_id,
                turn_id=turn_id,
                workspace_id=workspace_id,
                ordinal=ordinal,
                role=role,
                content=safe_content,
                content_blob_ref=content_blob_ref,
                content_sha256=compute_sha256(safe_content),
                visibility=visibility,
                redaction_status=redaction_status,
            )
            existing.append(record)
            return record

    def get_visible_messages(
        self,
        session_id: UUID,
        *,
        workspace_id: UUID,
        include_internal: bool = False,
    ) -> list[AiMessageRecord]:
        """Return workspace-isolated messages; filters internal/system messages by default."""
        with self._lock:
            owner = self._session_owners.get(session_id)
            if owner is None or owner != workspace_id:
                return []
            messages = list(self._messages.get(session_id, []))

        if include_internal:
            return messages
        return [msg for msg in messages if msg.visibility == AiVisibility.USER]

    def get_durable_summary(self, session_id: UUID, *, workspace_id: UUID) -> str | None:
        with self._lock:
            if self._session_owners.get(session_id) != workspace_id:
                return None
            return self._durable_summaries.get(session_id)

    def get_context_reading(
        self,
        session_id: UUID,
        *,
        workspace_id: UUID,
        policy: MemoryPolicy,
    ) -> ContextReading:
        """Compute context window utilization, headroom, and compaction recommendation."""
        visible = self.get_visible_messages(session_id, workspace_id=workspace_id)
        with self._lock:
            summary = (
                self._durable_summaries.get(session_id)
                if self._session_owners.get(session_id) == workspace_id
                else None
            )
            last_compaction_seq = (
                self._last_compaction_sequence.get(session_id)
                if self._session_owners.get(session_id) == workspace_id
                else None
            )

        input_units = 0
        output_units = 0
        tool_units = 0
        for msg in visible:
            units = _estimate_units(msg.content)
            if msg.role in {AiMessageRole.USER, AiMessageRole.SYSTEM}:
                input_units += units
            elif msg.role in {AiMessageRole.TOOL, AiMessageRole.APPROVAL}:
                tool_units += units
            else:
                output_units += units

        if summary:
            input_units += _estimate_units(summary)

        total_units = input_units + output_units + tool_units
        headroom = max(0, policy.max_context_units - total_units)
        utilization = min(1.0, round(total_units / policy.max_context_units, 4))
        compaction_recommended = (
            utilization >= policy.compaction_threshold_ratio
            or len(visible) > policy.rolling_window_messages
        )

        return ContextReading(
            session_id=session_id,
            workspace_id=workspace_id,
            message_count=len(visible),
            window_message_count=min(len(visible), policy.rolling_window_messages),
            total_input_units=input_units,
            total_output_units=output_units,
            total_tool_units=tool_units,
            max_context_units=policy.max_context_units,
            headroom_units=headroom,
            utilization_ratio=utilization,
            compaction_recommended=compaction_recommended,
            has_durable_summary=summary is not None,
            memory_scopes=list(policy.allowed_scopes),
            last_compaction_sequence=last_compaction_seq,
        )

    def build_rolling_window(
        self,
        session_id: UUID,
        *,
        policy: MemoryPolicy,
        workspace_id: UUID | None = None,
    ) -> tuple[str | None, list[AiMessageRecord]]:
        """Return (durable_summary, last_N_user_visible_messages) per MemoryPolicy."""
        with self._lock:
            owner = self._session_owners.get(session_id)
            if workspace_id is not None and owner is not None and owner != workspace_id:
                return None, []
            summary = self._durable_summaries.get(session_id)
            visible = [
                msg
                for msg in self._messages.get(session_id, [])
                if msg.visibility == AiVisibility.USER
            ]
        window = visible[-policy.rolling_window_messages :]
        return summary, window

    def compact_session(
        self,
        session_id: UUID,
        *,
        workspace_id: UUID,
        policy: MemoryPolicy,
        checkpoint_manager: CheckpointManager,
        sequence: int = 0,
        turn_id: UUID | None = None,
        artifact_refs: list[UUID] | None = None,
        policy_snapshot: dict[str, Any] | None = None,
    ) -> tuple[AiCheckpointRecord, str]:
        """Deterministically summarize older messages and persist a COMPACTION checkpoint."""
        visible = self.get_visible_messages(session_id, workspace_id=workspace_id)
        keep_count = policy.rolling_window_messages

        if len(visible) > keep_count:
            older_messages = visible[:-keep_count]
            retained_messages = visible[-keep_count:]
        elif len(visible) > 1:
            split_idx = len(visible) // 2
            older_messages = visible[:split_idx]
            retained_messages = visible[split_idx:]
        else:
            older_messages = visible
            retained_messages = visible

        with self._lock:
            previous_summary = self._durable_summaries.get(session_id)

        summary_lines: list[str] = []
        if previous_summary:
            summary_lines.append(previous_summary)
        for msg in older_messages:
            text_val = msg.content.get("text") or msg.content.get("summary") or msg.content
            snippet = scrub_text(str(text_val))[:160]
            summary_lines.append(f"[{msg.ordinal}:{msg.role.value}] {snippet}")

        durable_summary = "\n".join(summary_lines) if summary_lines else "Empty session context."
        window_start = retained_messages[0].ordinal if retained_messages else 1
        window_end = retained_messages[-1].ordinal if retained_messages else 0

        with self._lock:
            self._durable_summaries[session_id] = durable_summary
            self._last_compaction_sequence[session_id] = sequence

        state = CheckpointState(
            artifact_refs=list(artifact_refs or []),
            message_window_start_ordinal=window_start,
            message_window_end_ordinal=window_end,
            durable_summary=durable_summary,
            policy_snapshot=dict(policy_snapshot or policy.model_dump(mode="json")),
            metadata={
                "compacted_message_count": len(older_messages),
                "retained_message_count": len(retained_messages),
            },
        )
        checkpoint = checkpoint_manager.create_checkpoint(
            session_id=session_id,
            workspace_id=workspace_id,
            sequence=sequence,
            checkpoint_type=AiCheckpointType.COMPACTION,
            state=state,
            turn_id=turn_id,
            context_summary={
                "compacted_messages": len(older_messages),
                "retained_messages": len(retained_messages),
                "window_start_ordinal": window_start,
                "window_end_ordinal": window_end,
            },
        )
        return checkpoint, durable_summary

    def put_memory(self, entry: MemoryEntry, *, policy: MemoryPolicy) -> MemoryEntry:
        """Persist a scoped memory entry if permitted by MemoryPolicy.allowed_scopes."""
        if entry.scope not in policy.allowed_scopes:
            raise PermissionDeniedError(
                f"Memory scope '{entry.scope.value}' is not permitted by session memory policy",
                code=ErrorCode.PERMISSION_DENIED,
                details={
                    "requested_scope": entry.scope.value,
                    "allowed_scopes": [s.value for s in policy.allowed_scopes],
                },
            )
        key = (entry.workspace_id, entry.scope, entry.scope_id)
        with self._lock:
            self._memories.setdefault(key, []).append(entry)
        return entry

    def query_memory(
        self,
        *,
        workspace_id: UUID,
        scope: AiMemoryScope,
        scope_id: str,
        policy: MemoryPolicy,
    ) -> list[MemoryEntry]:
        """Retrieve scoped memory entries strictly bounded by workspace_id and allowed_scopes."""
        if scope not in policy.allowed_scopes:
            raise PermissionDeniedError(
                f"Memory scope '{scope.value}' is not permitted by session memory policy",
                code=ErrorCode.PERMISSION_DENIED,
                details={
                    "requested_scope": scope.value,
                    "allowed_scopes": [s.value for s in policy.allowed_scopes],
                },
            )
        key = (workspace_id, scope, scope_id)
        with self._lock:
            return list(self._memories.get(key, []))

    def delete_memory_by_scope(
        self,
        *,
        workspace_id: UUID,
        scope: AiMemoryScope,
        scope_id: str,
    ) -> int:
        """Delete all memory entries for a specific workspace + scope + scope_id."""
        key = (workspace_id, scope, scope_id)
        with self._lock:
            removed = self._memories.pop(key, [])
        return len(removed)
