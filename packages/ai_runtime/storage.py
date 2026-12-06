"""Private tenant-scoped AI object storage pipeline with SHA-256 verification and offloading."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from typing import Any
from uuid import UUID

from botocore.exceptions import BotoCoreError, ClientError

from packages.ai_runtime.contracts import BlobRef, canonical_json_bytes, compute_sha256
from packages.shared.config import BaseAppSettings
from packages.shared.enums import AiRetentionClass, ErrorCode
from packages.shared.errors import (
    BadRequestError,
    ExternalServiceError,
    FatalRuntimeError,
    NotFoundError,
    ValidationDomainError,
    WorkspaceAccessDeniedError,
)
from packages.shared.scrubbing import scrub_secrets
from packages.storage.keys import (
    build_ai_payload_key,
    sanitize_filename,
    validate_ai_storage_key,
)
from packages.storage.protocol import PresignedDownloadUrl, StorageBackend
from packages.storage.s3 import InMemoryStorageBackend, S3StorageBackend
from packages.storage.validation import detect_mime_from_magic_bytes

DEFAULT_MAX_PAYLOAD_BYTES = 10 * 1024 * 1024  # 10 MiB
DEFAULT_MAX_ATTACHMENT_BYTES = 25 * 1024 * 1024  # 25 MiB
DEFAULT_INLINE_MAX_BYTES = 16_384  # 16 KiB
DEFAULT_PREVIEW_MAX_CHARS = 512
_AUDIT_MIN_RETENTION_DAYS = 365 * 7

_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")

ALLOWED_AI_ATTACHMENT_MIME_TYPES: frozenset[str] = frozenset(
    {
        "image/png",
        "image/jpeg",
        "image/webp",
        "application/pdf",
        "text/plain",
        "text/markdown",
        "text/csv",
        "application/json",
        "audio/mpeg",
        "audio/wav",
        "video/mp4",
    }
)

BLOCKED_AI_ATTACHMENT_MIME_TYPES: frozenset[str] = frozenset(
    {
        "text/html",
        "application/xhtml+xml",
        "image/svg+xml",
        "application/javascript",
        "text/javascript",
        "application/x-javascript",
        "application/ecmascript",
        "application/x-executable",
        "application/x-msdownload",
        "application/x-dosexec",
        "application/x-sh",
        "application/x-shellscript",
        "application/vnd.microsoft.portable-executable",
        "application/x-mach-binary",
        "application/x-elf",
        "application/octet-stream",
    }
)

_BLOCKED_ATTACHMENT_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".html",
        ".htm",
        ".xhtml",
        ".svg",
        ".svgz",
        ".js",
        ".mjs",
        ".cjs",
        ".exe",
        ".dll",
        ".so",
        ".dylib",
        ".sh",
        ".bash",
        ".bat",
        ".cmd",
        ".ps1",
        ".php",
        ".py",
    }
)

_DISALLOWED_LEADING_TEXT_SIGNATURES: tuple[bytes, ...] = (
    b"<svg",
    b"<?xml",
    b"<!doctype html",
    b"<html",
    b"<script",
    b"#!/",
)

_DISALLOWED_BINARY_SIGNATURES: tuple[bytes, ...] = (
    b"MZ",
    b"\x7fELF",
    b"\xfe\xed\xfa\xce",
    b"\xfe\xed\xfa\xcf",
    b"\xcf\xfa\xed\xfe",
    b"\xce\xfa\xed\xfe",
)

_MAGIC_VERIFIED_MIME_TYPES: frozenset[str] = frozenset(
    {
        "image/png",
        "image/jpeg",
        "image/webp",
        "application/pdf",
        "video/mp4",
    }
)


def _normalize_mime(mime_type: str) -> str:
    cleaned = mime_type.split(";", 1)[0].strip().lower()
    if cleaned == "image/jpg":
        return "image/jpeg"
    return cleaned


def _truncate_value(
    value: Any,
    *,
    max_chars: int,
    max_items: int = 16,
    max_keys: int = 32,
    _depth: int = 0,
) -> Any:
    if _depth > 6:
        return "[TRUNCATED_DEPTH]"
    if isinstance(value, str):
        if len(value) > max_chars:
            return f"{value[:max_chars]}...[truncated]"
        return value
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, Mapping):
        result: dict[str, Any] = {}
        items = list(value.items())
        for idx, (k, v) in enumerate(items):
            if idx >= max_keys:
                result["__truncated_keys__"] = len(items) - max_keys
                break
            result[str(k)] = _truncate_value(
                v,
                max_chars=max_chars,
                max_items=max_items,
                max_keys=max_keys,
                _depth=_depth + 1,
            )
        return result
    if isinstance(value, (list, tuple)):
        bounded = [
            _truncate_value(
                item,
                max_chars=max_chars,
                max_items=max_items,
                max_keys=max_keys,
                _depth=_depth + 1,
            )
            for item in value[:max_items]
        ]
        if len(value) > max_items:
            bounded.append(f"...[{len(value) - max_items} more items]")
        return bounded
    text = str(value)
    if len(text) > max_chars:
        return f"{text[:max_chars]}...[truncated]"
    return text


def _build_redacted_preview(
    payload: Any,
    *,
    max_chars: int = DEFAULT_PREVIEW_MAX_CHARS,
) -> dict[str, Any]:
    """Produce a secret-redacted, size-bounded preview dict suitable for Postgres JSONB."""
    scrubbed = scrub_secrets(payload)
    bounded = _truncate_value(scrubbed, max_chars=max_chars)
    preview: dict[str, Any] = bounded if isinstance(bounded, dict) else {"value": bounded}

    max_preview_bytes = max(max_chars * 4, 2048)
    encoded = json.dumps(preview, sort_keys=True, separators=(",", ":"), default=str).encode(
        "utf-8"
    )
    if len(encoded) <= max_preview_bytes:
        return preview

    text_preview = encoded.decode("utf-8", errors="replace")[:max_chars]
    return {
        "truncated": True,
        "preview_text": f"{text_preview}...[truncated]",
    }


def _validate_tenant_ai_key(
    key: str,
    *,
    workspace_id: UUID,
    session_id: UUID | None = None,
) -> str:
    """Validate an AI object key and distinguish cross-workspace denial from malformed keys."""
    try:
        return validate_ai_storage_key(
            key,
            expected_workspace_id=workspace_id,
            expected_session_id=session_id,
        )
    except BadRequestError as exc:
        segments = key.split("/") if isinstance(key, str) else []
        if (
            len(segments) >= 2
            and segments[0] == "workspaces"
            and _UUID_RE.fullmatch(segments[1])
            and segments[1] != str(workspace_id).lower()
        ):
            other_ws = UUID(segments[1])
            try:
                validate_ai_storage_key(key, expected_workspace_id=other_ws)
            except BadRequestError:
                raise exc from None
            raise WorkspaceAccessDeniedError(
                "Access denied: AI storage object belongs to a different workspace"
            ) from exc
        raise


def get_retention_policy_days(
    retention_class: AiRetentionClass,
    settings: BaseAppSettings,
) -> int:
    """Resolve lifecycle retention window in days for a given AI storage retention class."""
    if retention_class == AiRetentionClass.TRANSIENT_PAYLOAD:
        return max(1, min(7, int(settings.ai_checkpoint_retention_days)))
    if retention_class == AiRetentionClass.CHECKPOINT:
        return max(1, int(settings.ai_checkpoint_retention_days))
    if retention_class == AiRetentionClass.EVENT_PAYLOAD:
        return max(1, int(settings.ai_event_retention_days))
    if retention_class in {AiRetentionClass.ATTACHMENT, AiRetentionClass.ARTIFACT}:
        return max(1, int(settings.ai_artifact_retention_days))
    if retention_class == AiRetentionClass.AUDIT_REQUIRED:
        return max(int(settings.ai_artifact_retention_days), _AUDIT_MIN_RETENTION_DAYS)
    raise ValidationDomainError(f"Unsupported retention class '{retention_class}'")


def scan_orphan_blobs(
    stored_keys: Iterable[str],
    referenced_keys: set[str],
    *,
    workspace_id: UUID,
) -> list[str]:
    """Return sorted workspace-scoped AI blob keys present in storage but unreferenced in DB."""
    orphans: list[str] = []
    seen: set[str] = set()
    for key in stored_keys:
        if key in seen or key in referenced_keys:
            continue
        try:
            validated = validate_ai_storage_key(key, expected_workspace_id=workspace_id)
        except BadRequestError:
            continue
        seen.add(validated)
        orphans.append(validated)
    orphans.sort()
    return orphans


class AiBlobStore:
    """Tenant-isolated private object storage facade for durable AI runtime payloads."""

    def __init__(
        self,
        backend: StorageBackend,
        *,
        max_payload_bytes: int = DEFAULT_MAX_PAYLOAD_BYTES,
        max_attachment_bytes: int = DEFAULT_MAX_ATTACHMENT_BYTES,
        preview_max_chars: int = DEFAULT_PREVIEW_MAX_CHARS,
    ) -> None:
        if max_payload_bytes <= 0:
            raise ValueError("max_payload_bytes must be positive")
        if max_attachment_bytes <= 0:
            raise ValueError("max_attachment_bytes must be positive")
        if preview_max_chars <= 0:
            raise ValueError("preview_max_chars must be positive")
        self._backend = backend
        self._max_payload_bytes = max_payload_bytes
        self._max_attachment_bytes = max_attachment_bytes
        self._preview_max_chars = preview_max_chars

    @property
    def bucket_name(self) -> str:
        return self._backend.bucket_name

    @property
    def backend(self) -> StorageBackend:
        return self._backend

    @staticmethod
    def get_retention_policy_days(
        retention_class: AiRetentionClass,
        settings: BaseAppSettings,
    ) -> int:
        return get_retention_policy_days(retention_class, settings)

    @staticmethod
    def scan_orphan_blobs(
        stored_keys: Iterable[str],
        referenced_keys: set[str],
        *,
        workspace_id: UUID,
    ) -> list[str]:
        return scan_orphan_blobs(stored_keys, referenced_keys, workspace_id=workspace_id)

    def write_json_blob(
        self,
        *,
        workspace_id: UUID,
        session_id: UUID,
        kind: str,
        payload: Any,
        retention_class: AiRetentionClass = AiRetentionClass.TRANSIENT_PAYLOAD,
        turn_id: UUID | None = None,
        checkpoint_id: UUID | None = None,
        event_id: UUID | None = None,
        sequence: int | None = None,
        artifact_id: UUID | None = None,
        max_payload_bytes: int | None = None,
    ) -> BlobRef:
        """Serialize secret-scrubbed JSON, enforce cap, write immutable blob FIRST."""
        scrubbed_payload = scrub_secrets(payload)
        raw_bytes = canonical_json_bytes(scrubbed_payload)
        limit = self._max_payload_bytes if max_payload_bytes is None else max_payload_bytes
        if len(raw_bytes) > limit:
            raise ValidationDomainError(
                f"AI JSON payload ({len(raw_bytes)} bytes) exceeds max limit ({limit} bytes)",
                code=ErrorCode.AI_PAYLOAD_TOO_LARGE,
                details={"size_bytes": len(raw_bytes), "max_payload_bytes": limit},
            )

        digest = compute_sha256(raw_bytes)
        key = build_ai_payload_key(
            workspace_id=workspace_id,
            session_id=session_id,
            kind=kind,
            sha256=digest,
            turn_id=turn_id,
            checkpoint_id=checkpoint_id,
            event_id=event_id,
            sequence=sequence,
            artifact_id=artifact_id,
        )

        # Write immutable object to private storage BEFORE returning any reference for DB commits.
        self._backend.put_object_bytes(
            key=key,
            data=raw_bytes,
            content_type="application/json",
        )

        preview = _build_redacted_preview(payload, max_chars=self._preview_max_chars)
        return BlobRef(
            bucket=self._backend.bucket_name,
            key=key,
            sha256=digest,
            content_type="application/json",
            size_bytes=len(raw_bytes),
            retention_class=retention_class,
            redacted_preview=preview,
        )

    def write_attachment_blob(
        self,
        *,
        workspace_id: UUID,
        session_id: UUID,
        asset_id: UUID,
        data: bytes,
        content_type: str,
        filename: str | None = None,
        expected_sha256: str | None = None,
        max_size_bytes: int | None = None,
        retention_class: AiRetentionClass = AiRetentionClass.ATTACHMENT,
    ) -> BlobRef:
        """Validate MIME/signature/size/SHA-256 and store under attachments/{asset_id}/original."""
        if not data:
            raise ValidationDomainError("Attachment payload must not be empty")

        limit = self._max_attachment_bytes if max_size_bytes is None else max_size_bytes
        if len(data) > limit:
            raise ValidationDomainError(
                f"AI attachment ({len(data)} bytes) exceeds max limit ({limit} bytes)",
                code=ErrorCode.AI_PAYLOAD_TOO_LARGE,
                details={"size_bytes": len(data), "max_size_bytes": limit},
            )

        safe_filename: str | None = None
        if filename is not None:
            lowered_name = filename.strip().lower()
            for ext in _BLOCKED_ATTACHMENT_EXTENSIONS:
                if lowered_name.endswith(ext):
                    raise ValidationDomainError(
                        f"Attachment extension '{ext}' is blocked for security reasons"
                    )
            safe_filename = sanitize_filename(filename)

        normalized_mime = _normalize_mime(content_type)
        if (
            normalized_mime in BLOCKED_AI_ATTACHMENT_MIME_TYPES
            or normalized_mime not in ALLOWED_AI_ATTACHMENT_MIME_TYPES
        ):
            raise ValidationDomainError(
                f"Attachment MIME type '{content_type}' is not permitted",
                details={"allowed_mime_types": sorted(ALLOWED_AI_ATTACHMENT_MIME_TYPES)},
            )

        header = data[:64]
        stripped_lower = header.lstrip().lower()
        for blocked_sig in _DISALLOWED_LEADING_TEXT_SIGNATURES:
            if stripped_lower.startswith(blocked_sig):
                raise ValidationDomainError(
                    "Attachment content matches a blocked active/script signature"
                )
        for binary_sig in _DISALLOWED_BINARY_SIGNATURES:
            if header.startswith(binary_sig):
                raise ValidationDomainError(
                    "Attachment content matches a blocked executable signature"
                )

        if normalized_mime in _MAGIC_VERIFIED_MIME_TYPES:
            detected = detect_mime_from_magic_bytes(header)
            if detected != normalized_mime:
                raise ValidationDomainError(
                    "Attachment magic bytes do not match declared MIME type",
                    details={"declared_mime": normalized_mime, "detected_mime": detected},
                )
        elif normalized_mime == "audio/wav":
            if len(header) < 12 or header[:4] != b"RIFF" or header[8:12] != b"WAVE":
                raise ValidationDomainError("Attachment does not match WAV header signature")
        elif normalized_mime == "audio/mpeg":
            is_id3 = header.startswith(b"ID3")
            is_mpeg_frame = len(header) >= 2 and header[0] == 0xFF and (header[1] & 0xE0) == 0xE0
            if not (is_id3 or is_mpeg_frame):
                raise ValidationDomainError("Attachment does not match MP3/MPEG header signature")

        digest = compute_sha256(data)
        if expected_sha256 is not None and digest != expected_sha256.strip().lower():
            raise ValidationDomainError(
                "Attachment SHA-256 verification failed",
                details={
                    "expected_sha256": expected_sha256.strip().lower(),
                    "actual_sha256": digest,
                },
            )

        key = build_ai_payload_key(
            workspace_id=workspace_id,
            session_id=session_id,
            kind="attachment",
            asset_id=asset_id,
        )
        self._backend.put_object_bytes(
            key=key,
            data=data,
            content_type=normalized_mime,
        )

        preview: dict[str, Any] = {
            "asset_id": str(asset_id),
            "content_type": normalized_mime,
            "size_bytes": len(data),
        }
        if safe_filename is not None:
            preview["filename"] = safe_filename

        return BlobRef(
            bucket=self._backend.bucket_name,
            key=key,
            sha256=digest,
            content_type=normalized_mime,
            size_bytes=len(data),
            retention_class=retention_class,
            redacted_preview=preview,
        )

    def maybe_offload_payload(
        self,
        payload: dict[str, Any],
        *,
        workspace_id: UUID,
        session_id: UUID,
        kind: str,
        inline_max_bytes: int = DEFAULT_INLINE_MAX_BYTES,
        retention_class: AiRetentionClass = AiRetentionClass.TRANSIENT_PAYLOAD,
        turn_id: UUID | None = None,
        checkpoint_id: UUID | None = None,
        event_id: UUID | None = None,
        sequence: int | None = None,
        artifact_id: UUID | None = None,
    ) -> tuple[dict[str, Any], BlobRef | None, str]:
        """Keep small payloads inline (scrubbed) and offload large payloads to private storage."""
        raw_bytes = canonical_json_bytes(payload)
        digest = compute_sha256(raw_bytes)
        if len(raw_bytes) <= inline_max_bytes:
            scrubbed = scrub_secrets(payload)
            safe_inline = scrubbed if isinstance(scrubbed, dict) else {}
            return safe_inline, None, digest

        blob_ref = self.write_json_blob(
            workspace_id=workspace_id,
            session_id=session_id,
            kind=kind,
            payload=payload,
            retention_class=retention_class,
            turn_id=turn_id,
            checkpoint_id=checkpoint_id,
            event_id=event_id,
            sequence=sequence,
            artifact_id=artifact_id,
        )
        inline_stub: dict[str, Any] = {
            "offloaded": True,
            "blob_key": blob_ref.key,
            "sha256": blob_ref.sha256,
            "size_bytes": blob_ref.size_bytes,
            "preview": blob_ref.redacted_preview,
        }
        return inline_stub, blob_ref, blob_ref.sha256

    def create_authorized_download_url(
        self,
        key: str,
        *,
        workspace_id: UUID,
        session_id: UUID | None = None,
        expires_in: int = 300,
        download_filename: str | None = None,
    ) -> PresignedDownloadUrl:
        """Issue a short-lived signed download URL strictly after tenant key verification."""
        validated_key = _validate_tenant_ai_key(
            key,
            workspace_id=workspace_id,
            session_id=session_id,
        )
        return self._backend.create_presigned_get_url(
            key=validated_key,
            expires_in=expires_in,
            download_filename=download_filename,
        )

    def _read_full_bytes(self, key: str) -> bytes:
        """Read full object bytes cleanly across InMemoryStorageBackend, S3, and custom backends."""
        if isinstance(self._backend, InMemoryStorageBackend):
            entry = self._backend._objects.get(key)
            if entry is None:
                raise NotFoundError("Requested AI blob does not exist in storage")
            return entry[0]

        if isinstance(self._backend, S3StorageBackend):
            try:
                resp = self._backend._internal_client.get_object(
                    Bucket=self._backend.bucket_name,
                    Key=key,
                )
                body = resp["Body"]
                try:
                    return body.read()
                finally:
                    body.close()
            except ClientError as exc:
                error_code = str(exc.response.get("Error", {}).get("Code", ""))
                status = int(exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0))
                if status == 404 or error_code in {"404", "NoSuchKey", "NotFound"}:
                    raise NotFoundError("Requested AI blob does not exist in storage") from exc
                raise ExternalServiceError("Failed to read AI blob from object storage") from exc
            except BotoCoreError as exc:
                raise ExternalServiceError("Object storage communication failed") from exc

        meta = self._backend.head_object(key=key)
        if meta.size_bytes == 0:
            return b""
        data = self._backend.read_object_prefix(key=key, num_bytes=meta.size_bytes)
        if len(data) < meta.size_bytes:
            raise FatalRuntimeError(
                "Storage backend truncated full AI blob read",
                details={"key": key, "expected_bytes": meta.size_bytes, "read_bytes": len(data)},
            )
        return data

    def read_and_verify_blob(
        self,
        key: str,
        *,
        workspace_id: UUID,
        expected_sha256: str,
        session_id: UUID | None = None,
    ) -> bytes:
        """Read a tenant-verified AI blob and enforce exact SHA-256 content integrity."""
        validated_key = _validate_tenant_ai_key(
            key,
            workspace_id=workspace_id,
            session_id=session_id,
        )
        data = self._read_full_bytes(validated_key)
        actual_sha256 = compute_sha256(data)
        expected_norm = expected_sha256.strip().lower()
        if actual_sha256 != expected_norm:
            raise FatalRuntimeError(
                "AI blob SHA-256 integrity verification failed",
                details={
                    "key": validated_key,
                    "expected_sha256": expected_norm,
                    "actual_sha256": actual_sha256,
                },
            )
        return data

    def delete_session_blobs(
        self,
        keys: Iterable[str],
        *,
        workspace_id: UUID,
        session_id: UUID,
    ) -> int:
        """Atomically validate all keys belong to (workspace_id, session_id), then delete them."""
        validated_keys: list[str] = []
        seen: set[str] = set()
        for key in keys:
            validated = _validate_tenant_ai_key(
                key,
                workspace_id=workspace_id,
                session_id=session_id,
            )
            if validated not in seen:
                seen.add(validated)
                validated_keys.append(validated)

        deleted = 0
        for validated in validated_keys:
            self._backend.delete_object(key=validated)
            deleted += 1
        return deleted
